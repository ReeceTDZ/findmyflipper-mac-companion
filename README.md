# FindMyFlipper Companion for macOS

Find your Flipper Zero nearby with live Bluetooth signal strength and **Play Alert** on supported firmware. The app can also decrypt and display Apple Find My network sightings after you connect an Apple Account.

## Getting started

- Use macOS 14 or later and install the [FindMy Flipper firmware app](https://github.com/MatthewKuKanich/FindMyFlipper) on a Flipper Zero you own.
- Connect the Flipper by USB and open the Mac app. Import the `.keys` file for the beacon already configured on the Flipper, or generate and import a new identity during setup.
- To find the Flipper nearby, enable Bluetooth on it, select it in the Mac app, and use the **Flipper** tab. Connection details and the sound alert depend on the firmware.
- For network sightings, open **Settings → Connect Apple Access** and complete Apple’s verification. Check **Map** after a nearby Apple device has reported a sighting. Reports can arrive with a delay.

Apple Account sign-in and network reports use Apple services that can change independently of this project. The app uses the Mac’s native device authentication and connects directly to Apple. Nearby Bluetooth works without Apple sign-in.

## Build

Install Xcode or the Xcode Command Line Tools, and [uv](https://docs.astral.sh/uv/getting-started/installation/). Run:

```sh
./build.sh
```

The build writes `dist/FindMyFlipper.app` with a bundled Python runtime. The downloadable Apple silicon build is ad-hoc signed and has no Apple notarization. The script only builds the bundle. It does not launch it or install it over an existing app.

## Data storage

The app stores private tracking keys in your Mac’s Keychain. Profiles, cached reports, and the local Apple session are kept in the app’s Application Support folder. Apple passwords and verification codes are used during sign-in and are never saved to disk. If you upload bug reports, exclude those local files and your Flipper’s `.keys` files.

## Credits

This macOS companion adapts [FindMyFlipperGUI](https://github.com/Arxhsz/FindMyFlipperGUI) and works with Matthew KuKanich’s [FindMyFlipper](https://github.com/MatthewKuKanich/FindMyFlipper). See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
