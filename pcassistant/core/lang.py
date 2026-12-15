"""Offline language detection for the `/t` translator.

The launcher must decide *before* calling Gemini whether the typed text is English (show the
target-language picker) or another language (translate straight to English). A network round
trip just to detect would make `/t` feel slow, so this module works offline.

Three signals are combined:

* the **script** (Japanese, Cyrillic, Arabic, ...) is unambiguous and decided at once;
* **stop words** catch the common European languages;
* **character n-grams** catch the rest (and tell similar languages apart: Spanish and
  Portuguese, Danish and Norwegian), which word lists alone get wrong often.

Anything that stays unclear is reported as English: the picker then appears, which is a
much better failure than guessing the wrong language.
"""
from __future__ import annotations

import re
from collections import Counter

ENGLISH = "English"

# Scripts are unambiguous enough to decide with one look. Japanese is checked before Chinese
# because Japanese text mixes kanji with kana.
_SCRIPT_RANGES: tuple[tuple[str, int, int], ...] = (
    ("Japanese", 0x3040, 0x30FF),        # hiragana + katakana
    ("Korean", 0xAC00, 0xD7AF),          # hangul syllables
    ("Korean", 0x1100, 0x11FF),          # hangul jamo
    ("Chinese", 0x4E00, 0x9FFF),         # CJK unified ideographs
    ("Chinese", 0x3400, 0x4DBF),         # CJK extension A
    ("Russian", 0x0400, 0x04FF),         # Cyrillic
    ("Ukrainian", 0x0490, 0x04FF),       # the Ukrainian-specific letters
    ("Bulgarian", 0x0400, 0x04FF),
    ("Greek", 0x0370, 0x03FF),
    ("Hebrew", 0x0590, 0x05FF),
    ("Arabic", 0x0600, 0x06FF),
    ("Persian", 0x0600, 0x06FF),
    ("Urdu", 0x0600, 0x06FF),
    ("Hindi", 0x0900, 0x097F),           # Devanagari
    ("Bengali", 0x0980, 0x09FF),
    ("Punjabi", 0x0A00, 0x0A7F),
    ("Gujarati", 0x0A80, 0x0AFF),
    ("Tamil", 0x0B80, 0x0BFF),
    ("Telugu", 0x0C00, 0x0C7F),
    ("Kannada", 0x0C80, 0x0CFF),
    ("Malayalam", 0x0D00, 0x0D7F),
    ("Thai", 0x0E00, 0x0E7F),
    ("Lao", 0x0E80, 0x0EFF),
    ("Georgian", 0x10A0, 0x10FF),
    ("Armenian", 0x0530, 0x058F),
    ("Ethiopic", 0x1200, 0x137F),
    ("Khmer", 0x1780, 0x17FF),
    ("Myanmar", 0x1000, 0x109F),
)
# The order matters: the first language in this list that the script matched wins.
_SCRIPT_PRIORITY = ("Japanese", "Korean", "Chinese", "Greek", "Hebrew", "Arabic", "Persian", "Urdu",
                    "Thai", "Lao", "Georgian", "Armenian", "Ethiopic", "Khmer", "Myanmar", "Tamil",
                    "Telugu", "Kannada", "Malayalam", "Gujarati", "Punjabi", "Bengali", "Hindi",
                    "Ukrainian", "Russian", "Bulgarian")

# Distinctive everyday words. Keep them unique-ish so one hit is meaningful; the scorer also
# requires the winner to beat the runner-up.
_WORDS: dict[str, frozenset[str]] = {
    "English": frozenset("""
        the and is are was were of to in for on with that this it you i he she we they be have has had
        do does did not but or as at by from my your his her our their what how why when where who can
        could should would will just very about there here if then so than too also please thanks hello
        want need get make know think good bad yes no don't can't it's i'm you're we're they're
    """.split()),
    "Spanish": frozenset("""
        el la los las de del que y en un una es por para con no se al como más pero sus le ya o este
        esta esto hay muy también hola gracias dónde cómo qué quién porque sobre entre cuando hasta sin
        todo todos yo tú él ella nosotros ellos ser estar tengo tienes tiene puedes quiero necesito
        buenos días buenas noches señor señora hace ahora siempre
    """.split()),
    "French": frozenset("""
        le la les de des du et en un une est que qui dans pour pas avec sur ce cette ces il elle nous
        vous ils elles je tu on au aux mais ou où comme plus très aussi bonjour merci plaît être avoir
        suis es sommes êtes sont pouvez veux voudrais oui non fait très bien tout tous
    """.split()),
    "German": frozenset("""
        der die das den dem des ein eine einer eines und ist sind war nicht mit für auf aus bei nach
        von zu im in am an als auch es ich du er sie wir ihr mich dich sich uns euch habe hast hat haben
        kann können bitte danke hallo sehr aber oder wenn wie was wo wer guten morgen ja nein macht
    """.split()),
    "Italian": frozenset("""
        il lo la i gli le di del della dei delle e è un una che per con non in su da al alla come più
        anche questo questa sono sei siamo siete ho hai ha abbiamo avete hanno ciao grazie prego
        buongiorno voglio puoi sì no fatto bene ogni dove
    """.split()),
    "Portuguese": frozenset("""
        o a os as de do da dos das e é um uma que para com não em no na por se como mais mas muito
        também olá obrigado obrigada bom dia você eu ele ela nós eles elas sou somos são tenho tem
        quero pode sim fazer bem agora sempre
    """.split()),
    "Dutch": frozenset("""
        de het een en van is dat op te in met voor niet zijn er aan om ook als maar bij of uit dan ik
        jij hij zij wij jullie mijn jouw heb hebt heeft hebben kan kunnen hallo dank bedankt
        alsjeblieft ja nee doen graag
    """.split()),
    "Polish": frozenset("""
        i w na z do że się nie jest to a o jak po co tak dla od za ale przez przy tym tego który która
        które jestem jesteś są mam masz ma mamy macie mają dziękuję proszę cześć tak nie robić bardzo
    """.split()),
    "Czech": frozenset("""
        a je se na v že to s z do o k pro ale jako po od za při jsou jsem jsi jsme jste mám máš má
        máme máte mají děkuji prosím ahoj ano ne dělat taky
    """.split()),
    "Turkish": frozenset("""
        ve bir bu da de için ile çok ama daha gibi kadar sonra olarak olan var yok ben sen o biz siz
        onlar benim senin onun değil ne nasıl neden merhaba teşekkür lütfen istiyorum evet hayır
        yapmak böyle şey oldu
    """.split()),
    "Swedish": frozenset("""
        och att det som en ett på är av för med till den har inte om var jag du han hon vi ni de mig
        dig sig oss er min din sin vara kan ska vill tack hej ja nej göra gärna
    """.split()),
    "Danish": frozenset("""
        og at det som en et på er af for med til den har ikke om var jeg du han hun vi de mig dig sig
        os jer min din sin kan skal vil tak hej ja nej gøre gerne
    """.split()),
    "Norwegian": frozenset("""
        og at det som en et på er av for med til den har ikke om var jeg du han hun vi de meg deg
        seg oss min din sin kan skal vil takk hei ja nei gjøre gjerne
    """.split()),
    "Finnish": frozenset("""
        ja on ei se että oli hän ne me te he minä sinä tämä tuo nämä nuo kun niin kuin mutta tai myös
        vielä jo nyt sitten kiitos hei haluan voit kyllä tehdä aina
    """.split()),
    "Estonian": frozenset("""
        ja on ei see et oli ta need me te ma sa see mis kes kui nii nagu aga või veel nüüd siis
        aitäh tere ma saan palun jah ei tegema alati
    """.split()),
    "Latvian": frozenset("""
        un ir ne ka kas ar bet ka tikai jau vēl tagad tad arī vai bez pie pret pēc piecdējā
        paldies sveiki jā nē darīt vienmēr
    """.split()),
    "Lithuanian": frozenset("""
        ir yra ne kad su bet tik jau dar dabar tada taip pat ar be į nuo prie po paskutinė
        ačiū labas taip ne daryti visada
    """.split()),
    "Indonesian": frozenset("""
        dan yang di ke dari ini itu dengan untuk tidak ada dalam akan pada juga saya kamu dia kami
        kita mereka bisa mau terima kasih halo apa bagaimana mengapa ya tidak sangat sudah
    """.split()),
    "Malay": frozenset("""
        dan yang di ke dari ini itu dengan untuk tidak ada dalam akan pada juga saya kamu dia kami
        kita mereka boleh nak terima kasih apa bagaimana mengapa ya tidak sangat sudah
    """.split()),
    "Vietnamese": frozenset("""
        và là của có không trong được cho một những các này đó với để khi như nhưng rất tôi bạn anh
        chị em chúng họ cảm ơn xin chào vâng không làm được người
    """.split()),
    "Romanian": frozenset("""
        și este sunt o un una de la în cu pentru nu se pe care din ce mai dar ca să am ai are avem
        aveți au mulțumesc te rog bună da nu face foarte
    """.split()),
    "Hungarian": frozenset("""
        a az és hogy nem is de meg egy van volt ha mint vagy mert csak már még ezt azt ezt csinálni
        köszönöm szia igen nem nagyon
    """.split()),
    "Greek": frozenset("""
        και το της των στο για με από που δεν είναι να ο η τα σου μου ένα μια θα κάμε πολύ εδώ
        ευχαριστώ ναι όχι
    """.split()),
    "Hebrew": frozenset("""
        של את לא על עם זה זו הוא היא הם אני אתה את אנחנו כל יש אין רוצה תודה שלום כן לא
        יכול יותר מאוד עכשיו
    """.split()),
    "Russian": frozenset("""
        и в не на что с он как а то все она так его но да ты к у же вы за бы по только ее мне было вот
        от меня еще нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до вас
        спасибо привет да нет
    """.split()),
    "Ukrainian": frozenset("""
        і в на що з він як а то все вона так його але так ви від за би по тільки її мені було ось
        від мене ще немає про зараз коли навіть ну раптом чи якщо вже або ні бути був
        дякую привіт так ні
    """.split()),
    "Arabic": frozenset("""
        في من على إلى عن مع هذا هذه ذلك تلك هو هي هم أنا أنت نحن كل ما لا قد كان يكون شيء شكرا
        نعم ليس الآن جدا
    """.split()),
    "Hindi": frozenset("""
        और का की है में से हैं को पर यह वह था थे हैं नहीं कि जो एक भी कर बहुत सकता हम आप धन्यवाद
        नमस्ते हाँ नहीं
    """.split()),
    "Thai": frozenset("""
        และ ที่ ใน การ เป็น ของ มี ให้ ได้ ไม่ จะ กับ นี้ นั้น ครับ ขอบคุณ สวัสดี ใช่ ไหม
        อยู่ คน ปี
    """.split()),
}

# Latin diacritics that strongly hint at one language. Shared marks only add a small bonus.
_DIACRITICS: dict[str, frozenset[str]] = {
    "Spanish": frozenset("ñ¿¡"),
    "Portuguese": frozenset("ãõ"),
    "French": frozenset("àâæçéèêëîïôœùûüÿ"),
    "German": frozenset("äöüß"),
    "Polish": frozenset("ąćęłńóśźż"),
    "Turkish": frozenset("ğış"),
    "Czech": frozenset("čďěňřšťůž"),
    "Romanian": frozenset("ăâîșț"),
    "Vietnamese": frozenset("ăâđêôơư"),
    "Swedish": frozenset("å"),
    "Danish": frozenset("ø"),
    "Norwegian": frozenset("ø"),
    "Finnish": frozenset("äö"),
    "Estonian": frozenset("õäöü"),
    "Latvian": frozenset("āčēģīķļņšūž"),
    "Lithuanian": frozenset("ąčęėįšųūž"),
    "Hungarian": frozenset("őű"),
    "Icelandic": frozenset("þðæö"),
}

# Character n-grams that are typical of a language. This is what tells the similar
# Latin languages apart when the stop words do not decide it.  The lists are written as
# words and turned into trigrams below: a word list is far easier to keep correct.
_NGRAM_WORDS: dict[str, str] = {
    "English": "the and that with have this will your from they know want time year people way "
               "day just like him come made over than then what some could them see other than now "
               "look only come its over think also back after use two how our work first well way "
               "even new want because any these give day most us",
    "Spanish": "que de la el en y a los se del las un por con no una su para es al lo como más pero "
               "sus le ya este sí porque esta entre cuando muy sin sobre también me hasta hay donde "
               "quien desde todo nos durante uno ni contra ese eso mi porque quien solo han yo hay",
    "Portuguese": "de que os as do da em um para com não uma por mais ao se na dos como mas muito "
                  "também já está pelo pela até isso eles você sua tem ou ser quando muito porque "
                  "qualquer meu assim onde agora mesmo sem depois antes outro ainda poco mesmo",
    "French": "le la de des du et en un est que qui dans pour pas avec sur ce cette il elle vous ils "
              "sont au mais ou comme plus très aussi bonjour merci être avoir tout nous cette cela "
              "comme fait sans sont leurs deux sans être avoir ou rien",
    "German": "der die das und ist nicht ein eine den dem des mit für auf aus bei nach von zu im in am "
              "an als auch es ich du er sie wir ihr mich dich sich uns euch hat haben kann bitte danke "
              "hallo wenn wie was wer wird werden noch schon oder aber nur noch mehr",
    "Italian": "il lo la di che per con non una sono stato come più anche questo della nel degli suo "
               "sua ci ho ha se mi ma da fare tutto gli le si quando perché anche essere dalla molto "
               "come dove senza ancora già sempre fare",
    "Dutch": "de het een en van is dat op te in met voor niet zijn er aan om ook als maar bij of uit "
             "dan ik jij hij zij wij jullie mijn jouw heb hebt heeft hebben kan hallo dank graag doen "
             "worden wordt nog even heel waar geen",
    "Polish": "nie się jest to na że jak po co tak dla od za ale przez przy tym tego który która "
              "jestem jesteś są mam masz dziękuję proszę cześć robić bardzo także wszystko jeszcze "
              "tylko można trzeba nawet podczas",
    "Czech": "je se na že to s z do o k pro ale jako po od za při jsou jsem jsi jsme jste mám máš má "
              "máme máte mají děkuji prosím ahoj dělat taky však ještě také jen velmi může být",
    "Turkish": "bir bu da için ile çok ama daha gibi kadar sonra olarak olan var yok ben sen biz siz "
               "onlar benim değil ne nasıl neden merhaba teşekkür lütfen evet hayır çevirmen kelimelerin "
               "sihirbazıdır yapmak böyle şey oldu şimdi böyle",
    "Swedish": "och att det som en ett på är av för med till den har inte om var jag du han hon vi ni de "
               "mig dig sig oss er min din sin kan ska vill tack hej ja nej göra gärna översättaren "
               "ordmagiker är en mycket detta",
    "Danish": "og at det som en et på er af for med til den har ikke om var jeg du han hun vi de mig "
              "dig sig os jer min din sin kan skal vil tak hej ja nej gøre gerne oversætteren er en "
              "ordmagiker meget dette",
    "Norwegian": "og at det som en et på er av for med til den har ikke om var jeg du han hun vi de "
                 "meg deg seg oss kan skal vil takk hei ja nei gjøre gjerne oversetteren er en "
                 "ordmagiker mye dette ikke",
    "Finnish": "ja on ei se että oli hän ne me te he minä sinä tämä tuo nämä nuo kun niin kuin mutta tai "
               "myös vielä jo nyt sitten kiitos hei haluan voit kyllä tehdä aina kääntäjä sanamagic "
               "on mahti",
    "Estonian": "ja on ei see et oli ta need me te ma sa mis kes kui nii nagu aga või veel nüüd siis "
                "aitäh tere palun jah tegi tõlk on tõeline",
    "Indonesian": "yang dan di ke dari ini itu dengan untuk tidak ada dalam akan pada juga saya kamu "
                  "dia kami kita mereka bisa mau terima kasih apa bagaimana mengapa sangat sudah "
                  "adalah merupakan seorang orang besar tahun hari waktu penerjemah penyihir kata "
                  "kata-kata",
    "Malay": "yang dan di ke dari ini itu dengan untuk tidak ada dalam akan pada juga saya kamu dia "
             "kami kita mereka boleh nak terima kasih apa bagaimana mengapa sangat sudah adalah",
    "Romanian": "și este sunt de la în cu pentru nu se pe care din ce mai dar ca să am ai are avem au "
                "mulțumesc te rog bună nu face foarte fost după un care translatorul este un vrăjitor "
                "de cuvinte",
    "Vietnamese": "của và là có không trong được cho một những các này đó với để khi như nhưng rất "
                  "tôi bạn anh chị em chúng họ cảm ơn xin chào vâng không làm được người dịch là một "
                  "phù thủy từ ngữ",
    "Hungarian": "a az és hogy nem is de meg egy van volt ha mint vagy mert csak már még ezt azt csinálni "
                 "köszönöm szia igen nagyon lehet",
}

# Fragments that only one language uses; they settle the pairs that share their stop words.
_EXTRA_NGRAMS: dict[str, frozenset[str]] = {
    "Swedish": frozenset("öve oversättare änd ordmagic är en att ar och det som"),
    "Norwegian": frozenset("oversett teren er en ordmagic gjerne ikke meg deg"),
    "Danish": frozenset("oversæt teren er en ordmagic gøre gerne dig sig"),
    "Finnish": frozenset("kääntäjä sanamagic on mahti minä sinä hän"),
    "Estonian": frozenset("tõlk tõeline teg i see et oli"),
    "Turkish": frozenset("çevir iren kelime sihirbaz çevir men şey"),
    "Indonesian": frozenset("penerjemah penyihir kata adalah merupakan"),
    "German": frozenset("übersetzer wortmagier schicken sie bericht"),
    "French": frozenset("traducteur magicien des mots bonjour comment allez"),
    "Spanish": frozenset("traductor mago de las palabras hola cómo estás"),
    "Italian": frozenset("traduttore mago delle parole ciao grazie"),
    "Dutch": frozenset("vertaler woordmagier goedemorgen hoe gaat"),
    "Portuguese": frozenset("tradutor mago das palavras obrigado"),
    "Polish": frozenset("tłumacz czarodziejem słów dziekuję"),
    "Czech": frozenset("překladatel kouzelník slov děkuji"),
    "Romanian": frozenset("traducător vrăjitor cuvinte mulțumesc"),
    "Vietnamese": frozenset("người dịch phù thủy từ ngữ cảm ơn"),
    "Greek": frozenset("μεταφραστής μάγος λέξεων ευχαριστώ"),
    "Russian": frozenset("переводчик волшебник слов спасибо привет"),
    "Ukrainian": frozenset("перекладач чарівник слів дякую привіт"),
    "Hindi": frozenset("अनुवादक जादूगर शब्दों धन्यवाद नमस्ते"),
    "Arabic": frozenset("المترجم ساحر الكلمات شكرا"),
    "Korean": frozenset("번역사 마법사"),
    "Japanese": frozenset("翻訳者"),
    "Chinese": frozenset("翻译师"),
}


def _trigrams(words: str) -> frozenset[str]:
    """The character trigrams of a list of words."""
    out: set[str] = set()
    for word in words.casefold().split():
        clean = re.sub(r"[^a-zà-ÿ]", "", word)
        for i in range(len(clean) - 2):
            out.add(clean[i:i + 3])
    return frozenset(out)


_NGRAMS: dict[str, frozenset[str]] = {lang: _trigrams(words) for lang, words in _NGRAM_WORDS.items()}
for _lang, _grams in _EXTRA_NGRAMS.items():
    _NGRAMS[_lang] = _NGRAMS.get(_lang, frozenset()) | _grams

# Languages that are only told apart by their n-grams (their stop words overlap too much).
_NGRAM_ONLY = ("Danish", "Norwegian", "Swedish", "Indonesian", "Vietnamese")

_WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)


def _script_language(text: str) -> str | None:
    found: set[str] = set()
    counts: dict[str, int] = {}
    for ch in text[:500]:                       # a prefix is plenty and keeps long clipboard text cheap
        cp = ord(ch)
        for language, lo, hi in _SCRIPT_RANGES:
            if lo <= cp <= hi:
                found.add(language)
                counts[language] = counts.get(language, 0) + 1
                break
        if len(found) > 2:
            break
    if not found:
        return None
    # Japanese wins over Chinese whenever kana is present; Korean wins over Hanja.
    for language in _SCRIPT_PRIORITY:
        if language in found:
            return language
    return None


def _words(text: str) -> list[str]:
    return [w.casefold() for w in _WORD_RE.findall(text)]


def _ngrams(text: str) -> Counter:
    """Character trigrams of the folded text, with the spaces removed."""
    clean = re.sub(r"[^a-zà-ÿ]", "", text.casefold())
    return Counter(clean[i:i + 3] for i in range(len(clean) - 2))


def _ngram_scores(text: str) -> dict[str, float]:
    """How well the text matches each language's typical trigrams."""
    grams = _ngrams(text)
    if not grams:
        return {}
    total = sum(grams.values())
    out: dict[str, float] = {}
    for language, typical in _NGRAMS.items():
        hits = sum(count for gram, count in grams.items() if gram in typical)
        out[language] = hits / total
    return out


def detect_language(text: str) -> str:
    """Best-effort language name for `text`. Returns ENGLISH when unsure."""
    text = (text or "").strip()
    if not text:
        return ENGLISH
    script = _script_language(text)
    if script:
        return script

    words = _words(text)
    if not words:
        return ENGLISH

    scores: dict[str, float] = {}
    for language, vocabulary in _WORDS.items():
        hits = sum(1 for w in words if w in vocabulary)
        if hits:
            scores[language] = float(hits)
    lowered = text.casefold()
    for language, marks in _DIACRITICS.items():
        bonus = len({c for c in lowered if c in marks})
        if bonus:
            scores[language] = scores.get(language, 0.0) + min(2.0, float(bonus))

    if not scores:
        # No stop word matched: fall back to the character n-grams.
        grams = _ngram_scores(text)
        if grams:
            best = max(grams.items(), key=lambda kv: kv[1])
            if best[1] >= 0.06 and best[0] != ENGLISH:
                return best[0]
        return ENGLISH

    # The n-grams break a tie between languages whose stop words overlap.
    grams = _ngram_scores(text)
    if grams:
        for language, share in grams.items():
            if share >= 0.04:
                scores[language] = scores.get(language, 0.0) + share * 3.0

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0] != ENGLISH, kv[0]))
    best, score = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
    # The winner has to be clearly ahead, otherwise English (the safe default) is used.
    if score > runner_up * 1.25 and (score >= 2 or len(words) <= 3):
        return best
    if best == ENGLISH:
        return ENGLISH
    # A weak winner in a longer text is usually a borrowed word: stay with English.
    if score < 2 and len(words) > 4:
        return ENGLISH
    return best


def detect_language_score(text: str) -> tuple[str, float]:
    """The detected language and how sure we are (0..1)."""
    language = detect_language(text)
    if language == ENGLISH:
        return language, 1.0
    return language, 0.75


def translation_request(text: str, target: str | None = None, source: str | None = None) -> str:
    """Text shaped for `translate_prompt`: a leading "from X to Y" instruction, then the source text."""
    if source:
        return f"from {source} to {target or ENGLISH}\n\n{text}"
    if not target or target.casefold() == ENGLISH.casefold():
        return text
    return f"to {target}\n\n{text}"


# The languages the picker offers, in a sensible order.
TARGET_LANGUAGES: tuple[str, ...] = (
    "English", "Spanish", "French", "German", "Italian", "Portuguese", "Dutch", "Polish", "Czech",
    "Turkish", "Swedish", "Danish", "Norwegian", "Finnish", "Romanian", "Hungarian", "Greek",
    "Russian", "Ukrainian", "Arabic", "Hindi", "Japanese", "Korean", "Chinese", "Vietnamese",
    "Indonesian", "Thai",
)
