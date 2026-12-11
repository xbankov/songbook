package io.github.xbankov.songbook;

import android.app.PendingIntent;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.util.Log;
import androidx.core.content.ContextCompat;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Lets the web app compare the installed version with the latest GitHub
 * Release and install a newer one. The version comes from the package itself,
 * which CI sets from the release tag, so it cannot drift from what is actually
 * installed.
 *
 * An install downloads the APK and its `.sha256` file from this repository's
 * releases, refuses the APK unless the digests match, and hands it to a
 * PackageInstaller session. Android then shows its own confirm dialog; a
 * sideloaded app cannot install silently.
 */
@CapacitorPlugin(name = "Updater")
public class UpdaterPlugin extends Plugin {

    private static final String TAG = "Updater";
    private static final String ACTION_INSTALL_STATUS = "io.github.xbankov.songbook.INSTALL_STATUS";
    private static final String PROGRESS_EVENT = "updateProgress";
    private static final int CONNECT_TIMEOUT_MS = 15_000;
    private static final int READ_TIMEOUT_MS = 30_000;
    // Far above the real APK size, but stops a runaway download filling the disk.
    private static final long MAX_APK_BYTES = 200L * 1024 * 1024;
    private static final long MAX_CHECKSUM_BYTES = 4 * 1024;
    private static final long BYTES_PER_MIB = 1024 * 1024;

    private static final String DOWNLOAD_FAILED_MESSAGE = "Could not download the update. Check the connection and try again.";

    private final ExecutorService worker = Executors.newSingleThreadExecutor();

    // Both are guarded by `this`. Only one install runs at a time.
    private PluginCall pendingInstall;
    private BroadcastReceiver installReceiver;

    /** A failed install step with a message the user can act on. */
    private static final class UpdateException extends Exception {

        final String code;

        UpdateException(String code, String message) {
            super(message);
            this.code = code;
        }
    }

    @PluginMethod
    public void getVersion(PluginCall call) {
        PackageInfo info;
        try {
            info = getContext().getPackageManager().getPackageInfo(getContext().getPackageName(), 0);
        } catch (PackageManager.NameNotFoundException e) {
            // Cannot happen for our own package; report it rather than guess a version.
            call.reject("Could not read the installed app version", e);
            return;
        }
        long versionCode = Build.VERSION.SDK_INT >= Build.VERSION_CODES.P
            ? info.getLongVersionCode()
            : info.versionCode;
        JSObject result = new JSObject();
        result.put("versionName", info.versionName);
        result.put("versionCode", versionCode);
        call.resolve(result);
    }

    /**
     * Download, verify and install a release APK. Resolves when Android reports
     * the install done (normally the app is replaced first) and rejects with a
     * code and a message for the user otherwise.
     */
    @PluginMethod
    public void installRelease(PluginCall call) {
        String url = call.getString("url");
        String checksumUrl = call.getString("checksumUrl");
        if (!ReleaseFiles.isReleaseAssetUrl(url) || !ReleaseFiles.isReleaseAssetUrl(checksumUrl)) {
            call.reject("Updates can only come from Songbook's GitHub releases.", "INVALID_URL");
            return;
        }
        if (!getContext().getPackageManager().canRequestPackageInstalls()) {
            call.reject(
                "Android does not allow Songbook to install updates yet. Allow it in settings, then tap Update again.",
                "INSTALL_NOT_ALLOWED"
            );
            return;
        }
        synchronized (this) {
            if (pendingInstall != null) {
                call.reject("An update is already being installed.", "UPDATE_IN_PROGRESS");
                return;
            }
            pendingInstall = call;
        }
        worker.execute(() -> downloadAndInstall(url, checksumUrl));
    }

    /** Open the system screen where the user lets Songbook install apps. */
    @PluginMethod
    public void openInstallSettings(PluginCall call) {
        Intent intent = new Intent(
            Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
            Uri.parse("package:" + getContext().getPackageName())
        );
        try {
            getActivity().startActivity(intent);
        } catch (ActivityNotFoundException e) {
            Log.w(TAG, "No settings screen for installing unknown apps", e);
            call.reject(
                "This device has no settings screen for this. Allow Songbook to install unknown apps in the system settings.",
                "NO_SETTINGS_SCREEN"
            );
            return;
        }
        call.resolve();
    }

    @Override
    protected void handleOnDestroy() {
        unregisterInstallReceiver();
        worker.shutdownNow();
        super.handleOnDestroy();
    }

    private void downloadAndInstall(String url, String checksumUrl) {
        File apk = new File(getContext().getCacheDir(), "update.apk");
        try {
            String expected = parseChecksum(downloadText(checksumUrl));
            String actual = downloadApk(url, apk);
            if (!expected.equals(actual)) {
                throw new UpdateException(
                    "CHECKSUM_MISMATCH",
                    "The downloaded update did not match its checksum, so it was not installed. Try again later."
                );
            }
            reportProgress("installing", null);
            install(apk);
        } catch (UpdateException e) {
            Log.w(TAG, "Update failed: " + e.getMessage());
            finishInstall(e.code, e.getMessage());
        } catch (IOException e) {
            Log.w(TAG, "Update download failed", e);
            finishInstall("DOWNLOAD_FAILED", DOWNLOAD_FAILED_MESSAGE);
        } catch (RuntimeException e) {
            // The worker thread is the boundary of this job: an unexpected error
            // must still reject the call, or the app would wait forever.
            Log.e(TAG, "Update failed unexpectedly", e);
            finishInstall("INSTALL_FAILED", "The update could not be installed. Try again later.");
        } finally {
            // A committed session keeps its own copy of the APK.
            if (apk.exists() && !apk.delete()) {
                Log.w(TAG, "Could not delete the downloaded update at " + apk);
            }
        }
    }

    private static String parseChecksum(String text) throws UpdateException {
        try {
            return ReleaseFiles.parseChecksum(text);
        } catch (IllegalArgumentException e) {
            throw new UpdateException("CHECKSUM_INVALID", "The release has no valid checksum, so it was not installed.");
        }
    }

    private static HttpURLConnection open(String url) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) URI.create(url).toURL().openConnection();
        connection.setConnectTimeout(CONNECT_TIMEOUT_MS);
        connection.setReadTimeout(READ_TIMEOUT_MS);
        // GitHub redirects release downloads to its file storage, also over HTTPS.
        connection.setInstanceFollowRedirects(true);
        int status = connection.getResponseCode();
        if (status != HttpURLConnection.HTTP_OK) {
            connection.disconnect();
            throw new IOException("GitHub answered " + status + " for " + url);
        }
        return connection;
    }

    private static String downloadText(String url) throws IOException {
        HttpURLConnection connection = open(url);
        try (InputStream in = connection.getInputStream()) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            ReleaseFiles.copyAndHash(in, out, connection.getContentLengthLong(), MAX_CHECKSUM_BYTES, done -> {});
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        } finally {
            connection.disconnect();
        }
    }

    private String downloadApk(String url, File target) throws IOException {
        HttpURLConnection connection = open(url);
        try (InputStream in = connection.getInputStream(); OutputStream out = new FileOutputStream(target)) {
            long total = connection.getContentLengthLong();
            long[] lastStep = { -1 };
            return ReleaseFiles.copyAndHash(in, out, total, MAX_APK_BYTES, done -> {
                // Report each new percent, or each MiB when the size is unknown,
                // so the web view is not flooded with events.
                long step = total > 0 ? done * 100 / total : done / BYTES_PER_MIB;
                if (step != lastStep[0]) {
                    lastStep[0] = step;
                    reportProgress("downloading", total > 0 ? step : null);
                }
            });
        } finally {
            connection.disconnect();
        }
    }

    private void reportProgress(String stage, Long percent) {
        JSObject event = new JSObject();
        event.put("stage", stage);
        if (percent != null) {
            event.put("percent", percent);
        }
        notifyListeners(PROGRESS_EVENT, event);
    }

    private void install(File apk) throws IOException {
        PackageInstaller installer = getContext().getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(
            PackageInstaller.SessionParams.MODE_FULL_INSTALL
        );
        params.setSize(apk.length());
        int sessionId = installer.createSession(params);
        try (PackageInstaller.Session session = installer.openSession(sessionId)) {
            try (InputStream in = new FileInputStream(apk); OutputStream out = session.openWrite("songbook.apk", 0, apk.length())) {
                byte[] buffer = new byte[64 * 1024];
                int read;
                while ((read = in.read(buffer)) != -1) {
                    out.write(buffer, 0, read);
                }
                session.fsync(out);
            }
            registerInstallReceiver();
            session.commit(statusIntent(sessionId).getIntentSender());
        } catch (IOException | RuntimeException e) {
            installer.abandonSession(sessionId);
            throw e;
        }
    }

    /**
     * Android reports the install result to this intent. It is limited to our
     * package and received by a receiver other apps cannot reach, because a
     * forged result could otherwise make the app open any activity.
     */
    private PendingIntent statusIntent(int sessionId) {
        Intent intent = new Intent(ACTION_INSTALL_STATUS).setPackage(getContext().getPackageName());
        // The installer adds the status to the intent, so it must be mutable.
        int flags = PendingIntent.FLAG_UPDATE_CURRENT;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            flags |= PendingIntent.FLAG_MUTABLE;
        }
        return PendingIntent.getBroadcast(getContext(), sessionId, intent, flags);
    }

    private synchronized void registerInstallReceiver() {
        if (installReceiver != null) {
            return;
        }
        installReceiver = new BroadcastReceiver() {
            @Override
            public void onReceive(Context context, Intent intent) {
                handleInstallStatus(intent);
            }
        };
        ContextCompat.registerReceiver(
            getContext(),
            installReceiver,
            new IntentFilter(ACTION_INSTALL_STATUS),
            ContextCompat.RECEIVER_NOT_EXPORTED
        );
    }

    private synchronized void unregisterInstallReceiver() {
        if (installReceiver != null) {
            getContext().unregisterReceiver(installReceiver);
            installReceiver = null;
        }
    }

    private void handleInstallStatus(Intent intent) {
        int status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        switch (status) {
            case PackageInstaller.STATUS_PENDING_USER_ACTION:
                showConfirmDialog(confirmIntent(intent));
                break;
            case PackageInstaller.STATUS_SUCCESS:
                finishInstall(null, null);
                break;
            case PackageInstaller.STATUS_FAILURE_ABORTED:
                finishInstall("INSTALL_CANCELLED", "The update was cancelled.");
                break;
            default:
                Log.w(TAG, "Install failed with status " + status + ": " + intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE));
                finishInstall(
                    "INSTALL_FAILED",
                    "Android could not install the update. Make sure there is enough free space, then try again."
                );
        }
    }

    @SuppressWarnings("deprecation")
    private static Intent confirmIntent(Intent statusIntent) {
        return Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
            ? statusIntent.getParcelableExtra(Intent.EXTRA_INTENT, Intent.class)
            : statusIntent.getParcelableExtra(Intent.EXTRA_INTENT);
    }

    private void showConfirmDialog(Intent confirm) {
        if (confirm == null) {
            Log.w(TAG, "The installer asked for confirmation without a dialog to show");
            finishInstall("INSTALL_FAILED", "Android did not show the install dialog. Try again.");
            return;
        }
        try {
            getActivity().startActivity(confirm);
        } catch (ActivityNotFoundException e) {
            Log.w(TAG, "Could not open the install dialog", e);
            finishInstall("INSTALL_FAILED", "Android did not show the install dialog. Try again.");
        }
    }

    /** Settle the pending install: resolve when {@code code} is null, otherwise reject. */
    private void finishInstall(String code, String message) {
        PluginCall call;
        synchronized (this) {
            call = pendingInstall;
            pendingInstall = null;
        }
        unregisterInstallReceiver();
        if (call == null) {
            return;
        }
        if (code == null) {
            call.resolve();
        } else {
            call.reject(message, code);
        }
    }
}
