# JPEG Screen Server

Source for `clashroyalebuildabot/data/jpeg-server.jar`, the small on-device
server the bot starts over ADB via `app_process` (see
`clashroyalebuildabot/jpeg_screen.py` for the wire protocol).

## Building

Requires JDK 17+ (`javac`) and an Android SDK with API 34+ (`android.jar`) and
`build-tools` (`d8`):

```bash
export ANDROID_HOME=/path/to/android/sdk
./jpeg_server/build.sh
```

This compiles `JpegServer.java` and writes the DEX jar to
`clashroyalebuildabot/data/jpeg-server.jar`. You can also build it in GitHub
Actions via the **Build JPEG Server** workflow (`.github/workflows/jpeg-server.yml`).
