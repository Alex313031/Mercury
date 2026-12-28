# Mercury privacy notice

Effective date: 2026-12-28. This notice describes the Mercury configuration in
this repository. Distributors that change it must describe their own changes.

Mercury is an independent Firefox-derived browser maintained by Alex313031,
gz83 and contributors. It is not published, sponsored or endorsed by Mozilla.
The maintainer has confirmed that this distribution operates no Mercury-owned
telemetry, crash-report, browser-update or other user-data collection service.
That does not mean the browser makes no network connections.

## Information on your device

Your browser profile can contain history, bookmarks, cookies, site storage,
saved passwords, downloads, settings and extension data. Mercury restores the
previous session by default. Use Settings to inspect and clear stored data;
removing a profile can leave its files on disk. In the profile manager,
**Don't Delete Files** removes the profile from the list while retaining its
data; **Delete Files** removes the profile and its files. This does not remove
downloads or backup copies stored elsewhere, or data held by a Sync service.
Private browsing does not make you anonymous to websites, network
operators or a signed-in service, and does not erase downloaded files or saved
bookmarks. See Mozilla's [profile-removal instructions](https://support.mozilla.org/en-US/kb/profile-manager-create-remove-switch-firefox-profiles)
for the upstream profile-manager options.

## Network connections and recipients

| Feature | Recipient and information involved | Control or condition |
| --- | --- | --- |
| Browsing and searches | Websites and the selected search provider receive requests, your network address and information you submit. Search suggestions can transmit typed input when enabled. | Search, address-bar and site-permission settings; website choices. |
| DNS and connection checks | The configured DNS resolver, encrypted-DNS provider or upstream connectivity-check service can receive relevant requests and your network address. | Network settings, regional defaults, operating-system configuration and enterprise policy. |
| Location | Google or the operating system's location provider can process location-related information; an authorized website can receive your estimated location. See Location services below. | Website location permissions, including saved grants, and applicable operating-system controls. |
| Malware/phishing protection and security data | The configured upstream providers can receive list-update or lookup requests and associated network metadata. What a lookup sends depends on the enabled protection and provider. | Security settings and the upstream implementation. Mercury does not claim these features are disabled. |
| Extensions | The bundled policy requests uBlock Origin from addons.mozilla.org. AMO and configured extension-update servers receive download/update requests. Extensions can access data allowed by their permissions and have their own policies. | Inspect `about:policies`, `about:addons`, permissions and each extension's settings. |
| Mozilla accounts and Sync | If you sign in or enable Sync, the relevant Mozilla services receive account and synchronization traffic under their own notices. | Account/Sync settings. Hiding account promotions does not disable Sync. |
| Media and DRM | When supported and enabled, DRM components or their providers can receive module-download, update and licence requests. Media websites receive playback requests. | DRM/EME and website settings; availability differs by platform. |
| Project links and downloads | Opening project pages, releases or Issues sends requests to GitHub. Mozilla product links go to their actual operators. | These links identify external services; their terms and privacy notices apply there. |

Mercury's supplied build profiles disable the application updater and crash
reporter. Its product defaults disable the listed telemetry senders, studies
and selected sponsored-content features. These switches do not disable every
upstream service, operating-system report, extension request or site request.
See the configuration details in the repository's
[preferences guide](https://github.com/Alex313031/Mercury/blob/main/docs/PREFERENCES.md).
Existing profile settings and local policies can differ from these defaults.

## Location services

A website's Geolocation API request is subject to its location permission,
including any permission you have already saved, and applicable operating-system
permissions. If allowed, the website can receive estimated coordinates and an
accuracy estimate. Review or revoke website grants in Mercury's location
permission settings; review system location access in your operating system.
Revoking access does not delete information already shared. Denying this
permission does not prevent websites from estimating your general location
from the IP address visible in ordinary web requests.

On Linux, the default network location provider is Google's Geolocation API.
When it makes a request, Google receives your IP address and may receive nearby
Wi-Fi access-point MAC addresses and signal strengths to estimate your location.
Availability depends on the build configuration and network access. Location
estimates may be cached on your device and reused across browser sessions.
See Google's [Geolocation API request documentation](https://developers.google.com/maps/documentation/geolocation/requests-geolocation)
and [privacy policy](https://policies.google.com/privacy).

The default macOS configuration enables Apple's Core Location provider;
Windows enables the Windows location provider. These providers use the
operating system's location services and controls, whose data processing is
governed by the provider's notices. See Apple's
[Mac location controls](https://support.apple.com/guide/mac-help/mh35873/mac)
and [privacy policy](https://www.apple.com/legal/privacy/), and the
[Microsoft privacy statement](https://www.microsoft.com/en-us/privacy/privacystatement).
Provider selection can differ with platform or local settings; the Google
network-provider description applies whenever that provider is used.

## Third parties and retention

Mercury maintainers do not receive browsing histories or crash reports through
a Mercury-owned service in this distribution. Information you send to a website,
extension, DNS resolver, location provider, Mozilla service or GitHub is processed
by that recipient; their retention, deletion and account controls are governed
by their own notices.
Relevant references include [Mozilla privacy notices](https://www.mozilla.org/privacy/)
and [GitHub's privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).
This notice does not promise that those providers collect nothing or use a
particular retention period.

## Contact and changes

Use [Mercury Issues](https://github.com/Alex313031/Mercury/issues) for general questions
or to request a suitable channel for a sensitive concern. Issues are public:
do not post passwords, tokens, complete browser profiles, private browsing
history, or unredacted logs. A private submission channel is not currently
specified, so request one before sending sensitive information.

The maintainers must update this notice before introducing a Mercury-owned
data service or materially changing the described behaviour. The notice is
packaged with the application so users can retain the version accompanying
their download. Actual network behaviour still needs verification on each
released platform; this source review is not a traffic-capture audit.
