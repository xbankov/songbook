package io.github.xbankov.songbook;

import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.os.Build;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * Lets the web app compare the installed version with the latest GitHub
 * Release. The version comes from the package itself, which CI sets from the
 * release tag, so it cannot drift from what is actually installed.
 */
@CapacitorPlugin(name = "Updater")
public class UpdaterPlugin extends Plugin {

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
}
