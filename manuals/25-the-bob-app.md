# Manual 25: The Bob app (Mac and Android)

A proper app for driving Bob, watching his camera, chatting with him and checking on him, with a secure connection that is **on
by default** and nothing to configure. It lives in the `app/` folder (Flutter), and talks to a secure port Bob opens (HTTPS, 8443).

**Status:** the connection code is tested **against the real Python server**: pairing, the certificate pinning, commands, driving,
video, unpairing and the failure cases. **It is in use on the real Bob** (December 2026), on a Mac, an Android phone and an Android
tablet: pairing, the picture, driving (also from far away on mobile data, and over Bluetooth), PINs and Manage Bob. Not yet tried for
real: the app updating itself, and renaming or claiming a device.

---

## What you get

The app opens on a **home page**: the BOB name, whether he's online, "Welcome back, *your name*." and three cards: what he's doing right now, what
Claude has cost today (and all time), and the Pi's temperature (or which room he's in). Tap a card for the details. **Scroll down** (or swipe up) and the welcome page really scrolls away upwards while a second, white screen rises from below with
three rounded cards on it, and the four icons glide out from the bottom bar to the edges of the screen. The cards show what he's thinking, **who's on** (people on the shared console, app devices used in the last two minutes, web dashboard users) and
his recent tasks. Scroll back up and everything returns. Let go half way and it finishes the move by itself. The bar along the bottom has four icons;
tap one to open that section, and tap it again (or tap the BOB name) to go back home. It follows your device's light or dark setting by default; under **More, Appearance** you can force **Light** or **Dark**, or go back to **Auto** (follow the device). The choice is remembered.

The welcome uses the name you give when you pair (or "Adam" from a device called "Adam's Mac"); change it under More. The fonts are bundled
(open licences, `app/assets/fonts`). The look is based on `temp/bobapp-homereference.png`.

| Section | |
|---|---|
| **One Bob only** | a switch on the first setup screen (and in More): hides the list of Bobs and the button to add another |
| **Your profile** | the More page says who you are on this Bob; switches your profile doesn't allow are hidden (manual 32) |
| **Drive** (with a **Bluetooth** card for when there is no Wi-Fi: [manual 31](31-bluetooth-control.md)) | live camera, a thumb stick (or W A S D / arrows and Space = emergency stop on a Mac), a Slow switch, and two on/off switches: **AI thinking** and **Follow me** |
| **Status** | what he's doing, what Claude has cost (this run, today, all time), the Pi's temperature, load, memory and power warnings, recent events |
| **Chat** | the live log, and a box to talk to him or type a `/command` |
| **More** | on/off switches for **AI thinking, Follow me, Sleep, Sound, Camera and Emergency stop** (blue or red when on, white when off; the screen changes at once and flips back if Bob can't be reached), `/check`, `/usage`, **go to a room** (the Go button becomes Stop while he's on the way), light/dark, music, and unpairing |

The red **EMERGENCY STOP** button is on every screen, home included. (It isn't in the reference design, but a robot that moves needs a stop button within reach.) A banner appears if he can't be reached or if the e-stop is on.

## First time: pairing (about a minute)

1. Make sure Bob is running with `[stream] https = true` (the default) and `openssl` is installed (`sudo apt-get install -y openssl avahi-utils`).
   The first start makes his certificate.
2. In Bob's console (or `bob-console`), type **`/pair`**. It shows a code like `K7PQ-2M9X-4TWD`, good for 5 minutes and one device. The
   code is an **invite for one person**: plain `/pair` is for you, and the owner can type **`/pair Sam`** to make one for Sam (see
   "Who is who" below).
3. Open the app. **Add Bob** lists the Bobs it finds on the network (Bonjour). Pick yours, or type `bobcena.local:8443`.
4. Enter the code and a name for this device ("Adam's Mac"), and tap **Pair**.

That's it: from then on the app opens straight to Bob. The welcome on the home page uses the name Bob gives back, which is the person
the invite was made for.

**Looking after devices** (the owner): in the app, **Manage Bob, Devices**, and the three dots next to a device; or in Bob's console:

| Command | What it does |
|---|---|
| `/devices` | every paired device, whose it is and when it was last used |
| `/devices rename NAME to NEW NAME` | another name. It stays paired, and Bluetooth goes on working |
| `/devices claim NAME for PERSON` | say whose a device is that is "nobody yet" |
| `/devices remove NAME` | take it out; it must pair again |

On the Drive page the picture **pauses while you can't see the app** (another app in front, the phone locked, the window hidden) and comes back when you return. That
saves Bob's Wi-Fi and processor, and your battery and data. On a slow connection, such as mobile data far from home, you get fewer pictures a second, so that
what you see is up to date and your driving gets through.

## Who is who

Bob knows people by name, **ignoring upper and lower case** ("SAM" and "sam" are the same person):

- **The owner** is the account Bob runs as (on your Pi, that's you). The head admin.
- **A Pi person** is anyone with their own login on the Pi (the ones who use the shared console, manual 20). The system checks who they are.
- **An app-only person** has no login on the Pi. That is allowed, so a friend can still use the app, but a login is better: it is checked
  by the system instead of being just a word someone typed.

Rules, all enforced by Bob and not by Claude:
- **Nobody can claim a real login by typing it.** A name that belongs to a login on the Pi can only be paired with an invite from that
  same person or from the owner. If someone types such a name in the app without an invite, Bob refuses and says who to ask.
- **Who may invite whom:** the owner can invite anyone, including app-only names (`/pair Grandma Jo`). Everyone else can only invite
  themselves (`/pair`).
- **The invite's name wins** over whatever is typed in the app. `/devices` shows who each device belongs to. Devices paired before
  this existed, and shared tablets made personal again, show "nobody yet" and still work. The owner can say whose they are (`/devices claim`, above): from
  then on the device may do what that person may do. A device that is already somebody's can't be claimed: remove it and pair it again.

## How the connection stays secure

- **Encrypted.** Everything goes over HTTPS. Bob makes his own certificate the first time (in `certs/`, never committed).
- **Pinned.** When you pair, the app remembers the exact certificate and from then on refuses any other, so a stranger on the Wi-Fi who
  pretends to be Bob is rejected. (A normal browser would show a warning for a self-made certificate; the app doesn't need to trust anyone but Bob.)
- **The code is never sent.** App and Bob each *prove* they know it (a keyed hash that also covers the certificate), and the code is 12
  characters, one use, five minutes. Someone in the middle can neither learn it nor reuse it. Wrong guesses lock an address out for a minute.
- **A token per device.** Pairing gives that device its own secret token. Bob keeps only a hash of it (`devices.json`). Unpairing a device
  cuts it off at once, even a video stream already running.
- **Same limits as the web dashboard.** A paired device can do what the phone dashboard can (drive, pause, chat, sleep, go to a room...). It
  cannot `/quit`, wipe notes, run `/update`, pair other devices, or power the Pi off (unless you allow `"dashboard"` under `[power]`, manual 21).
- **Only the app API is on the secure port.** The browser pages are not served there, so adding HTTPS doesn't open the dashboard to your network.

**Things to know.** The token is kept in the app's private storage on the device, not in the system keychain. Bob announces himself on the
network (name and a short piece of his certificate's fingerprint), which anyone on the same network can see; pairing still needs your code.
Deleting Bob's `certs/` folder makes a new certificate and every device has to pair again.

## Finding Bob again when his address changes

The app remembers where Bob was. If it can't reach him for a few seconds it looks for him with Bonjour and, if it finds a Bob with the
same certificate, follows him to his new address. This works on the same network. Across houses (a friend's Wi-Fi) he gets a new address and
the app finds him again the same way; the pairing stays valid.

## Building the app (on your Mac)

```bash
cd app
flutter pub get
flutter test                              # unit and widget tests (the Python server tests need BOB_PYTHON=python3)
flutter run -d macos                      # run it
flutter build macos                       # a Bob.app in build/macos/Build/Products/Release/
```
**Android:** install Android Studio (it adds the command-line tools), run `flutter doctor --android-licenses`, plug in a phone with USB
debugging on, then `flutter run -d <phone>` or `flutter build apk`. Allow "nearby devices / local network" if asked. The Bonjour search needs
the phone on the same Wi-Fi as Bob.

## Sharing it with friends

**The easy way: let GitHub build it.** `.github/workflows/build-app.yml` builds the Mac app and the Android APK on GitHub's own computers
(no Android tools needed on your Mac) after running the tests. Either:
- **publish a release** on GitHub (Releases, Draft a new release, choose a tag, Publish): the workflow attaches `Bob-mac.zip` and
  `Bob-android.apk` to it a few minutes later; or
- open the repository's **Actions** tab, choose **Build the Bob app**, **Run workflow**, then download the files from that run's page.

Friends you add to the private repository (Settings, Collaborators) can download from the release page; or download the files yourself and send them.

**Opening it, the first time**
- *Mac:* unzip it and try to open **Bob.app**; macOS blocks it because it isn't signed with an Apple developer identity (it isn't malware). Click
  Done, then **System Settings, Privacy & Security, scroll to Security, "Bob was blocked", Open Anyway**, and confirm. Once per Mac. (On macOS 14 and
  older, right-click, Open also works; on 15 and later it doesn't.) If it says the app is "damaged", run `xattr -cr` on it once, then repeat the steps above.
  Signing and notarising it properly needs an Apple Developer account ($99 a year); not set up.
- *Android:* open the APK; allow "install unknown apps" for the browser or file app when asked. The APK is signed with a debug key, which is fine for sideloading.

**Each friend pairs their own device** with a code from `/pair` (manual 25, above), on the same network as Bob.

**Building the Mac app yourself.** `flutter build macos --release` makes a universal (Apple and Intel) app. On a very new macOS beta it can stop with
"does not contain architectures arm64 x86_64"; build for this Mac's chip only instead:
`FLUTTER_XCODE_ARCHS=arm64 flutter build macos --release`, then
`ditto -c -k --keepParent build/macos/Build/Products/Release/Bob.app Bob-mac.zip`. (That zip works on Apple-silicon Macs only; GitHub's build makes the universal one.)
I tried this here: the zip is 8.7 MB and the unzipped app starts.

## Troubleshooting

| Problem | Fix |
|---|---|
| `/pair` says the secure port isn't running | check the log for `HTTPS (the Bob app) is off:`; install openssl, or look for a port clash on 8443 |
| The app doesn't list Bob | not on the same network, or `avahi-utils` isn't installed on the Pi (`sudo apt-get install -y avahi-utils`, restart Bob). Type `bobcena.local:8443` or his IP instead |
| "that code didn't work" | it expired (5 minutes), was used, or has a typo; run `/pair` again |
| "his answer did not check out" | the reply wasn't from the Bob that made the code. Nothing was saved. Pair again on a network you trust |
| "The certificate doesn't match" | something else is answering at Bob's address, or his `certs/` folder was recreated. If it was you, unpair and pair again |
| "Bob no longer recognises this device" | it was removed with `/devices remove`; tap Pair again |
| No picture | the camera is off (`/camera on`), or the camera is stuck (`/check`) |
| "The connection is too slow to drive safely" | your moves take more than 0.7 seconds to reach Bob, so he ignores them instead of doing them late. Get closer to the Wi-Fi, or use [Bluetooth](31-bluetooth-control.md) |
| Bob doesn't move, but everything else works | the app is older than Bob: he only takes driving from an app that numbers its moves (26.12 or newer). Update the app. Stop and the emergency stop work from any version |
| Mac asks to allow local network access | allow it; without it Bonjour can't find Bob (you can still type his address) |

## More than one Bob

The app can hold several Bobs (yours and a friend's, say). Open **More**, then **Your Bobs**: tap one to switch to him, or **Add another Bob**
to pair a new one (the screen has a **Back to my Bobs** button). Each Bob has his own code, device name and welcome name. Only the Bob you
are using is contacted, and switching stops the wheels of the one you leave. **Unpair from ...** forgets just the Bob you are using. Pairing
the same Bob again replaces him instead of adding a copy. An app from before 26.12 keeps its one Bob automatically.

## Updating the app

Open **More**, then **App updates**. The app asks GitHub for the newest release (it also asks once when it starts). If there is a
newer one, an **Update** button appears. You never need the browser:

- **Mac:** the app downloads the new version, checks it against the checksum GitHub published and that it is properly signed, then
  quits, swaps itself for the new one and opens again. The old copy is kept until the new one is in place, and put back if anything
  goes wrong. Bob has to be somewhere you can write to (Applications is fine). To do this the Mac app runs **without Apple's app
  sandbox** (a sandboxed app can't replace itself); it still only talks to the Bob you paired, and still pins his certificate.
- **Android:** the app downloads the update and hands it to Android's installer. Android always asks you to tap **Install**; no app
  can skip that. The first time, Android also asks you to allow Bob to install apps (a settings page opens; switch it on and tap Update again).
  Android 7 has one switch for all apps instead, **Unknown sources**, and says so itself when it is off.
- If something is missing (no file for your device, or a download that doesn't match its checksum) the app tells you and installs nothing.

On Android, an update only installs over the old app if both were signed with the same key, and with a higher build number.

- **Releases from 26.12 on** are signed with one fixed key, kept as GitHub secrets, and each build gets a higher build number, so a new
  APK installs over the old one. (Builds before that used a throw-away key: uninstall the old app once.)
- **The key** is made once by whoever runs the project. It lives in a private folder (`~/.bob-signing/`) and in four GitHub secrets
  (`BOB_KEYSTORE_BASE64`, `BOB_KEYSTORE_PASSWORD`, `BOB_KEY_PASSWORD`, `BOB_KEY_ALIAS`). **Back that folder up somewhere safe.** If the
  key is lost, nobody can update the Android app any more: everyone would have to uninstall and reinstall.
- A release that can't find the key stops with an error, instead of quietly shipping an APK nobody could update. A test build run by hand
  only warns. After each build the workflow prints the signing key's fingerprint in the run summary, so you can check it never changes.
