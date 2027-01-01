# Fission touch test

This standalone Android app checks whether a fresh guest can install an
APK, open its launcher activity and accept a tap. It uses the Android
framework directly, requests no permissions and saves no files.

From the Fission checkout, choose an unused output directory outside the
repository. The script needs Bash, JDK 17 or 21, OpenSSL, zip and a local
Android SDK. It uses `ANDROID_HOME` or `~/Android/Sdk`. The defaults are
`BUILD_TOOLS=36.0.0` and `ANDROID_PLATFORM=android-36.1`.

```sh
out=$(mktemp -d)
tests/android-demo/build.sh "$out"
sha256sum "$out/Fission-Demo.apk"
```

The build runs offline, signs with a fresh temporary identity, verifies
the signature and alignment, then removes the signing material. Rebuilds
have different signatures and checksums. Use a fresh disposable device
for each build.

Select `Fission-Demo.apk` when testing deployment. The package is
`org.anomalous.fission.demo` and the launcher is `.MainActivity`.
On the **Touch test** screen, press **Send pulse**. The counter should
change from **00** to **01**, the ring should advance and **Pulse 1
received** should appear. Tap again to check that input still works.
