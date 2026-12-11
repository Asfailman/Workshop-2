# Run Campus Bot on the DAMAN tablet

1. Install Android SDK Platform 35 in Android Studio and select JDK 17 as the Gradle JDK. The tablet must run Android 6.0 (API 23) or later.
2. Install Python 3.10+ and Ollama on the backend computer. Open a terminal in this project folder and run:

   ```powershell
   python -m pip install -r requirements.txt
   ollama pull llama3.2:3b
   python scripts/run_backend.py
   ```

   Keep Ollama and the Python backend running. Visit `http://localhost:8000/api/v1/health` on the computer to check the backend.
3. Connect the computer and DAMAN tablet to the same local network. Uncomment `workshopBackendUrl` in the root `gradle.properties` and replace the example IP with the computer's LAN IPv4 address.
4. Open this outer project folder in Android Studio and sync Gradle. Enable USB debugging on the tablet, connect it, and select it as the target device. Select the `app` run configuration and click **Run**.
5. Open **Campus Bot** on the tablet and allow microphone access. The app uses the tablet's Android text-to-speech engine for spoken replies. The default speech locale is en-US and can be set with `speechLocale` in the root `gradle.properties`.

The app provides chat, spoken replies, and campus directions. Physical movement and arm gestures are outside this tablet-only version.
