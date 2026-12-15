"""The Windows catalogue behind the launcher: settings deep links and admin consoles.

Every row here is Microsoft's public contract, typed in by hand — nothing is read out of
Raycast's installation.  Two kinds of entry:

* **Settings pages** (``open_uri``) — ``ms-settings:`` URIs.  The trust policy opens these
  without asking (``TRUSTED_URI_SCHEMES``), which is right: a settings page can't hurt you.
* **Admin consoles** (``launch``) — the ``.msc`` consoles Windows ships (Device Manager,
  Services…) and the couple of classic ``.exe`` tools worth having.  ``.msc`` files open
  like ordinary files; the ``.exe`` ones ask first, like every executable.

Registry Editor is deliberately absent: one wrong key and the machine is a brick.

Each row is ``(action, target, id, title, subtitle, keywords, glyph)``.
"""
from __future__ import annotations

import os

_SYS32 = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32")

CatalogRow = tuple[str, str, str, str, str, tuple[str, ...], str]

SETTINGS_PAGES: tuple[CatalogRow, ...] = (
    # System
    ("open_uri", "ms-settings:notifications", "notifications", "Notifications", "Choose which apps can send notifications",
     ("notifications", "notification settings", "do not notify", "toasts"), "moon"),
    ("open_uri", "ms-settings:multitasking", "multitasking", "Multitasking", "Snap windows, virtual desktops and alt-tab",
     ("multitasking", "snap", "snap assist", "virtual desktops", "alt tab"), "desktop"),
    ("open_uri", "ms-settings:clipboard", "clipboard", "Clipboard", "Clipboard history and sync across devices",
     ("clipboard", "clipboard history", "paste sync", "cloud clipboard"), "clipboard"),
    ("open_uri", "ms-settings:about", "about", "About this PC", "Device name, processor, RAM and Windows version",
     ("about", "about this pc", "system information", "rename pc", "device name", "specs"), "info"),
    ("open_uri", "ms-settings:activation", "activation", "Activation", "Check whether Windows is activated and change product key",
     ("activation", "activate windows", "product key", "licence"), "check"),
    ("open_uri", "ms-settings:recovery", "recovery", "Recovery", "Reset, restore or roll back this PC",
     ("recovery", "reset this pc", "restore", "roll back", "reset windows"), "refresh"),
    ("open_uri", "ms-settings:crossdevice", "crossdevice", "Nearby sharing", "Share files with nearby devices without internet",
     ("nearby sharing", "share nearby", "share with phone", "share files nearby"), "apps"),
    # Devices
    ("open_uri", "ms-settings:printers", "printers", "Printers & scanners", "Add or manage printers and scanners",
     ("printers", "printer", "print", "add printer", "scanner", "scan"), "desktop"),
    ("open_uri", "ms-settings:pen", "pen", "Pen & Windows Ink", "Press actions and handwriting options",
     ("pen", "ink", "stylus", "handwriting", "windows ink"), "image"),
    ("open_uri", "ms-settings:usb", "usb", "USB", "Choose what USB plugging does",
     ("usb", "usb settings", "usb selective suspend"), "apps"),
    ("open_uri", "ms-settings:autoplay", "autoplay", "AutoPlay", "What happens when you plug in a drive",
     ("autoplay", "auto play", "cd", "dvd", "usb drive pop up"), "play"),
    ("open_uri", "ms-settings:connecteddevices", "connecteddevices", "Bluetooth & devices", "Add or manage Bluetooth, audio and other devices",
     ("connected devices", "devices", "add device", "pair device"), "bluetooth"),
    # Network & internet
    ("open_uri", "ms-settings:network-ethernet", "ethernet", "Ethernet", "Wired network settings and IP",
     ("ethernet", "wired network", "lan", "ip address", "static ip"), "network"),
    ("open_uri", "ms-settings:network-vpn", "vpn", "VPN", "Add or connect to a virtual private network",
     ("vpn", "virtual private network", "work vpn"), "lock"),
    ("open_uri", "ms-settings:network-proxy", "proxy", "Proxy", "Set up a network proxy server",
     ("proxy", "proxy server", "http proxy", "pac"), "network"),
    ("open_uri", "ms-settings:network-airplanemode", "airplaneplane", "Airplane mode", "Turn off all wireless radios",
     ("airplane mode", "flight mode", "aeroplane mode"), "bolt"),
    ("open_uri", "ms-settings:network-mobilehotspot", "hotspot", "Mobile hotspot", "Share this PC's internet connection",
     ("mobile hotspot", "hotspot", "tethering", "share internet"), "network"),
    ("open_uri", "ms-settings:datausage", "datausage", "Data usage", "How much data your apps have used",
     ("data usage", "bandwidth", "metered connection", "download usage"), "chart"),
    ("open_uri", "ms-settings:network-status", "networkstatus", "Network properties", "Properties of the network you are on",
     ("network properties", "network status page", "link speed"), "network"),
    ("open_uri", "ms-settings:network-adapter", "adapter", "Network adapter options", "Change adapter options and advanced settings",
     ("adapter", "network adapter", "change adapter", "dns servers", "network and sharing center"), "network"),
    ("open_uri", "ms-settings:advancedsharing", "advancedsharing", "Advanced sharing", "Public folder sharing and file/printer sharing",
     ("advanced sharing", "public folder", "file sharing", "printer sharing"), "apps"),
    # Personalization
    ("open_uri", "ms-settings:personalization-background", "background", "Background", "Wallpaper — picture, colour or slideshow",
     ("wallpaper", "background", "change wallpaper", "desktop background"), "image"),
    ("open_uri", "ms-settings:colors", "colors", "Colors", "Accent colour, dark mode and transparency",
     ("colors", "colour", "accent color", "dark mode", "light mode", "transparency"), "sun"),
    ("open_uri", "ms-settings:themes", "themes", "Themes", "Pick or create a Windows theme",
     ("themes", "theme", "windows themes"), "image"),
    ("open_uri", "ms-settings:lockscreen", "lockscreen", "Lock screen", "What shows when the PC is locked",
     ("lock screen", "lockscreen", "screen saver"), "lock"),
    ("open_uri", "ms-settings:personalization-start", "start", "Start", "What the Start menu shows and where",
     ("start menu", "start settings", "recent apps", "show more tiles"), "apps"),
    ("open_uri", "ms-settings:fonts", "fonts", "Fonts", "View, install and remove fonts",
     ("fonts", "font", "install font", "typeface"), "doc"),
    # Apps
    ("open_uri", "ms-settings:maps", "offlinemaps", "Offline maps", "Download maps for offline use",
     ("offline maps", "maps", "download maps"), "disk"),
    ("open_uri", "ms-settings:appsforwebsites", "websites", "Apps for websites", "Which sites open in which app",
     ("apps for websites", "website apps", "open links in app"), "apps"),
    ("open_uri", "ms-settings:optionalfeatures", "optionalfeatures", "Optional features", "Add or remove Windows features and capabilities",
     ("optional features", "windows features", "add feature", "net framework", "hyper-v", "wsl"), "apps"),
    # Accounts
    ("open_uri", "ms-settings:yourinfo", "yourinfo", "Your info", "Your Microsoft account and profile picture",
     ("your info", "account info", "profile", "profile picture", "microsoft account"), "info"),
    ("open_uri", "ms-settings:emailandaccounts", "emailandaccounts", "Email & accounts", "Accounts used for email, calendar and contacts",
     ("email and accounts", "mail accounts", "account for mail"), "doc"),
    ("open_uri", "ms-settings:signinoptions", "signinoptions", "Sign-in options", "PIN, fingerprint, face and password settings",
     ("sign-in options", "sign in", "pin", "fingerprint", "windows hello", "password"), "lock"),
    ("open_uri", "ms-settings:workplace", "workplace", "Work or school access", "Connect this PC to your work or school",
     ("work access", "school access", "join domain", "work or school", "azure ad join"), "lock"),
    ("open_uri", "ms-settings:family-group", "family", "Family & other users", "Manage family safety and other accounts",
     ("family", "family safety", "parental controls", "other users", "add account"), "apps"),
    ("open_uri", "ms-settings:sync", "sync", "Sync your settings", "Remember passwords, language and appearance across PCs",
     ("sync", "sync settings", "roaming", "sync across devices"), "refresh"),
    ("open_uri", "ms-settings:backup", "backup", "Backup", "Back up your files and settings to OneDrive",
     ("backup", "back up", "onedrive backup", "backup settings"), "disk"),
    # Time & language
    ("open_uri", "ms-settings:regionlanguage", "region", "Region & language", "Country, region, formats and language preferences",
     ("region", "language", "country", "change language", "display language", "format", "add language"), "list"),
    ("open_uri", "ms-settings:typing", "typing", "Typing", "Touch keyboard and typing insights",
     ("typing", "touch keyboard", "on-screen keyboard", "keyboard layout"), "keyboard"),
    ("open_uri", "ms-settings:speech", "speech", "Speech", "Voice recognition and spoken language",
     ("speech", "voice", "dictation", "speech recognition"), "volume_up"),
    # Gaming
    ("open_uri", "ms-settings:gaming-gamebar", "gamebar", "Game bar", "The overlay for captures and widgets",
     ("game bar", "xbox game bar", "game overlay", "capture"), "play"),
    ("open_uri", "ms-settings:gaming-gamecaptures", "gamedvr", "Captures", "Record game clips and screenshots",
     ("captures", "game captures", "record gameplay", "game dvr"), "image"),
    ("open_uri", "ms-settings:gaming-gamemode", "gamemode", "Game mode", "Give games priority on this PC",
     ("game mode", "gaming mode", "performance for games"), "bolt"),
    ("open_uri", "ms-settings:gaming-xboxnetworking", "xbox", "Xbox network", "Xbox multiplayer network settings",
     ("xbox", "xbox network", "nat type", "multiplayer"), "apps"),
    # Accessibility
    ("open_uri", "ms-settings:easeofaccess-narrator", "narrator", "Narrator", "Read the screen aloud",
     ("narrator", "screen reader", "read aloud"), "volume_up"),
    ("open_uri", "ms-settings:easeofaccess-magnifier", "magnifier", "Magnifier", "Zoom in on parts of the screen",
     ("magnifier", "magnify", "zoom screen"), "zoom_in"),
    ("open_uri", "ms-settings:easeofaccess-highcontrast", "contrast", "High contrast", "A higher-contrast theme",
     ("high contrast", "contrast theme", "colour blind"), "sun"),
    ("open_uri", "ms-settings:easeofaccess-closedcaptioning", "captions", "Captions", "Sizes, colours and fonts for closed captions",
     ("captions", "closed captions", "subtitles style"), "doc"),
    ("open_uri", "ms-settings:easeofaccess-keyboard", "easekbd", "Keyboard (accessibility)", "Sticky, Filter and Toggle Keys",
     ("sticky keys", "filter keys", "toggle keys", "accessibility keyboard"), "keyboard"),
    ("open_uri", "ms-settings:easeofaccess-display", "easedisplay", "Display (accessibility)", "Text size and visual effects",
     ("text size", "make text bigger", "accessibility display"), "desktop"),
    # Privacy
    ("open_uri", "ms-settings:privacy-location", "location", "Location", "Which apps may use your location",
     ("location", "location privacy", "gps", "location access"), "info"),
    ("open_uri", "ms-settings:privacy-webcam", "camera", "Camera", "Which apps may use the camera",
     ("camera", "camera privacy", "webcam"), "image"),
    ("open_uri", "ms-settings:privacy-microphone", "microphone", "Microphone", "Which apps may use the microphone",
     ("microphone", "mic privacy"), "volume_up"),
    ("open_uri", "ms-settings:privacy-notifications", "privacy_notifications", "App notifications", "Which apps may show notifications",
     ("app notifications", "notification privacy", "silence app"), "moon"),
    ("open_uri", "ms-settings:privacy-backgroundapps", "backgroundapps", "Background apps", "Which apps may run in the background",
     ("background apps", "background access", "stop background apps"), "apps"),
    ("open_uri", "ms-settings:privacy-feedback", "diagnostics", "Diagnostic data", "How much diagnostic data Windows sends",
     ("diagnostic data", "telemetry", "feedback", "privacy diagnostics"), "chart"),
    ("open_uri", "ms-settings:privacy-activityhistory", "history", "Activity history", "What Windows remembers about what you do",
     ("activity history", "timeline", "activity feed"), "clock"),
    ("open_uri", "ms-settings:privacy-radios", "radios", "Radios", "Let apps control Wi-Fi and Bluetooth",
     ("radios", "radio control", "apps control wifi"), "network"),
    ("open_uri", "ms-settings:privacy-customdevices", "otherdevices", "Other devices", "Access to devices without drivers (like phones)",
     ("other devices", "unpaired devices", "custom devices"), "apps"),
    # Update & security
    ("open_uri", "ms-settings:windowsdefender", "windowsdefender", "Windows Security", "Virus & threat protection and firewalls",
     ("windows security", "defender", "antivirus", "virus", "ransomware", "firewall settings", "windows defender"), "lock"),
    ("open_uri", "ms-settings:troubleshoot", "troubleshoot", "Troubleshoot", "Fix problems with Windows automatically",
     ("troubleshoot", "troubleshooter", "fix problems", "audio troubleshooter"), "refresh"),
    ("open_uri", "ms-settings:findmydevice", "findmydevice", "Find my device", "Remember this PC's location when you lose it",
     ("find my device", "lost pc", "locate pc"), "info"),
    ("open_uri", "ms-settings:developers", "developers", "For developers", "Developer Mode and advanced settings",
     ("developer", "developer mode", "dev mode", "sideload", "remote debugging"), "terminal"),
)

ADMIN_TOOLS: tuple[CatalogRow, ...] = (
    ("launch", os.path.join(_SYS32, "devmgmt.msc"), "devmgmt", "Device Manager", "Every piece of hardware, with driver controls",
     ("device manager", "drivers", "devmgmt", "hardware manager", "update driver", "uninstall device"), "apps"),
    ("launch", os.path.join(_SYS32, "services.msc"), "services", "Services", "Start, stop and configure Windows services",
     ("services", "services.msc", "restart service", "background services", "service manager"), "list"),
    ("launch", os.path.join(_SYS32, "eventvwr.msc"), "eventvwr", "Event Viewer", "What Windows logged while nobody was looking",
     ("event viewer", "eventvwr", "event logs", "error logs", "windows log"), "list"),
    ("launch", os.path.join(_SYS32, "diskmgmt.msc"), "diskmgmt", "Disk Management", "Partitions, volumes and drive letters",
     ("disk management", "diskmgmt", "partitions", "format drive", "shrink volume", "change drive letter"), "disk"),
    ("launch", os.path.join(_SYS32, "compmgmt.msc"), "compmgmt", "Computer Management", "One console for disks, services, users and more",
     ("computer management", "compmgmt", "mmc", "manage this pc"), "desktop"),
    ("launch", os.path.join(_SYS32, "taskschd.msc"), "taskschd", "Task Scheduler", "Programs that run on a schedule",
     ("task scheduler", "taskschd", "scheduled tasks", "scheduled jobs", "automate task"), "clock"),
    ("launch", os.path.join(_SYS32, "netplwiz.exe"), "netplwiz", "User Accounts", "Account sign-in and automatic logon",
     ("user accounts", "netplwiz", "automatic logon", "password at startup", "users"), "apps"),
    ("launch", os.path.join(_SYS32, "rstrui.exe"), "rstrui", "System Restore", "Roll Windows back to a restore point",
     ("system restore", "rstrui", "restore point", "roll back windows", "undo update"), "refresh"),
    ("launch", os.path.join(_SYS32, "certmgr.msc"), "certmgr", "Certificate Manager", "Personal and trusted root certificates",
     ("certificates", "certmgr", "certificate store", "trusted root"), "doc"),
    ("launch", os.path.join(_SYS32, "perfmon.msc"), "perfmon", "Performance Monitor", "Live counters for CPU, disk, network and memory",
     ("performance monitor", "perfmon", "performance counters", "cpu chart"), "chart"),
    ("launch", os.path.join(_SYS32, "resmon.exe"), "resmon", "Resource Monitor", "Real-time CPU, memory, disk and network in detail",
     ("resource monitor", "resmon", "memory usage", "disk activity", "network activity"), "chart"),
    ("launch", os.path.join(_SYS32, "msconfig.exe"), "msconfig", "System Configuration", "Startup items and boot troubleshooting",
     ("system configuration", "msconfig", "boot options", "disable startup"), "apps"),
    ("launch", os.path.join(_SYS32, "cleanmgr.exe"), "cleanmgr", "Disk Cleanup", "Delete temporary files and Windows junk safely",
     ("disk cleanup", "cleanmgr", "free disk space", "delete temp files"), "trash"),
    ("launch", os.path.join(_SYS32, "dxdiag.exe"), "dxdiag", "DirectX Diagnostic Tool", "What your graphics and sound hardware report",
     ("dxdiag", "directx", "gpu info", "graphics card", "driver versions"), "info"),
    ("launch", os.path.join(_SYS32, "wf.msc"), "wf", "Windows Firewall (Advanced)", "Inbound and outbound rules with exceptions",
     ("firewall", "wf.msc", "advanced firewall", "inbound rules", "outbound rules"), "lock"),
)

CATALOG: tuple[CatalogRow, ...] = SETTINGS_PAGES + ADMIN_TOOLS
