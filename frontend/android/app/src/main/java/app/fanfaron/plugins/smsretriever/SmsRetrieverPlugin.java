package app.fanfaron.plugins.smsretriever;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.os.Build;
import android.util.Base64;
import android.util.Log;

import androidx.annotation.NonNull;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.google.android.gms.auth.api.phone.SmsRetriever;
import com.google.android.gms.auth.api.phone.SmsRetrieverClient;
import com.google.android.gms.tasks.Task;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;

/**
 * Capacitor plugin for SMS OTP auto-retrieval using Google's SMS Retriever API.
 * No SMS permissions required.
 */
@CapacitorPlugin(name = "SmsRetriever")
public class SmsRetrieverPlugin extends Plugin {

    private static final String TAG = "SmsRetrieverPlugin";
    private BroadcastReceiver smsReceiver;

    @PluginMethod
    public void startListening(PluginCall call) {
        Log.d(TAG, "startListening called");

        SmsRetrieverClient client = SmsRetriever.getClient(getContext());
        Task<Void> task = client.startSmsRetriever();

        task.addOnSuccessListener(aVoid -> {
            Log.d(TAG, "SMS Retriever started successfully");
            registerSmsReceiver(call);
        });

        task.addOnFailureListener(e -> {
            Log.e(TAG, "Failed to start SMS Retriever", e);
            call.reject("Failed to start SMS Retriever: " + e.getMessage(), e);
        });
    }

    @PluginMethod
    public void stopListening(PluginCall call) {
        Log.d(TAG, "stopListening called");
        unregisterSmsReceiver();
        call.resolve();
    }

    @PluginMethod
    public void getAppSignature(PluginCall call) {
        Log.d(TAG, "getAppSignature called");

        try {
            ArrayList<String> signatures = computeAppSignatures();
            if (signatures != null && !signatures.isEmpty()) {
                JSObject result = new JSObject();
                result.put("signature", signatures.get(0));
                Log.d(TAG, "App signature: " + signatures.get(0));
                call.resolve(result);
            } else {
                call.reject("Failed to compute app signature");
            }
        } catch (Exception e) {
            Log.e(TAG, "Error computing app signature", e);
            call.reject("Error computing app signature: " + e.getMessage(), e);
        }
    }

    private void registerSmsReceiver(PluginCall call) {
        if (smsReceiver != null) {
            Log.d(TAG, "Receiver already registered");
            return;
        }

        smsReceiver = new SmsBroadcastReceiver(call);
        IntentFilter filter = new IntentFilter(SmsRetriever.SMS_RETRIEVED_ACTION);

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            getContext().registerReceiver(smsReceiver, filter, Context.RECEIVER_EXPORTED);
        } else {
            getContext().registerReceiver(smsReceiver, filter);
        }

        Log.d(TAG, "SMS receiver registered");
    }

    private void unregisterSmsReceiver() {
        if (smsReceiver != null) {
            try {
                getContext().unregisterReceiver(smsReceiver);
                Log.d(TAG, "SMS receiver unregistered");
            } catch (Exception e) {
                Log.e(TAG, "Error unregistering receiver", e);
            }
            smsReceiver = null;
        }
    }

    /**
     * Compute the app signature hash for SMS Retriever.
     * The hash is derived from the package name and signing certificate.
     */
    private ArrayList<String> computeAppSignatures() {
        ArrayList<String> appSignatures = new ArrayList<>();

        try {
            String packageName = getContext().getPackageName();
            PackageManager pm = getContext().getPackageManager();
            Signature[] signatures;

            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                signatures = pm.getPackageInfo(
                        packageName,
                        PackageManager.GET_SIGNING_CERTIFICATES
                ).signingInfo.getApkContentsSigners();
            } else {
                signatures = pm.getPackageInfo(
                        packageName,
                        PackageManager.GET_SIGNATURES
                ).signatures;
            }

            for (Signature signature : signatures) {
                String hash = computeHash(packageName, signature.toCharsString());
                if (hash != null) {
                    appSignatures.add(hash);
                }
            }
        } catch (PackageManager.NameNotFoundException e) {
            Log.e(TAG, "Package not found", e);
        }

        return appSignatures;
    }

    /**
     * Compute the 11-character hash from package name and signature.
     */
    private String computeHash(String packageName, String signature) {
        String appInfo = packageName + " " + signature;
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            md.update(appInfo.getBytes(StandardCharsets.UTF_8));
            byte[] hashBytes = md.digest();

            // Truncate to first 9 bytes
            hashBytes = Arrays.copyOfRange(hashBytes, 0, 9);

            // Base64 encode and take first 11 characters
            String base64Hash = Base64.encodeToString(
                    hashBytes,
                    Base64.NO_PADDING | Base64.NO_WRAP
            );
            return base64Hash.substring(0, 11);
        } catch (NoSuchAlgorithmException e) {
            Log.e(TAG, "SHA-256 not available", e);
            return null;
        }
    }

    @Override
    protected void handleOnDestroy() {
        super.handleOnDestroy();
        unregisterSmsReceiver();
    }
}
