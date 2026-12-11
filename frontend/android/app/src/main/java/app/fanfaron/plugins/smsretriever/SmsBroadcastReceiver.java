package app.fanfaron.plugins.smsretriever;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.util.Log;

import com.getcapacitor.JSObject;
import com.getcapacitor.PluginCall;
import com.google.android.gms.auth.api.phone.SmsRetriever;
import com.google.android.gms.common.api.CommonStatusCodes;
import com.google.android.gms.common.api.Status;

/**
 * BroadcastReceiver for SMS Retriever API.
 * Receives the SMS and extracts the message body.
 */
public class SmsBroadcastReceiver extends BroadcastReceiver {

    private static final String TAG = "SmsBroadcastReceiver";
    private final PluginCall call;

    public SmsBroadcastReceiver(PluginCall call) {
        this.call = call;
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!SmsRetriever.SMS_RETRIEVED_ACTION.equals(intent.getAction())) {
            return;
        }

        Log.d(TAG, "SMS received");

        Bundle extras = intent.getExtras();
        if (extras == null) {
            call.reject("No extras in SMS intent");
            return;
        }

        Status status = (Status) extras.get(SmsRetriever.EXTRA_STATUS);
        if (status == null) {
            call.reject("No status in SMS intent");
            return;
        }

        switch (status.getStatusCode()) {
            case CommonStatusCodes.SUCCESS:
                String message = (String) extras.get(SmsRetriever.EXTRA_SMS_MESSAGE);
                Log.d(TAG, "SMS message received successfully");

                JSObject result = new JSObject();
                result.put("message", message);
                call.resolve(result);
                break;

            case CommonStatusCodes.TIMEOUT:
                Log.d(TAG, "SMS retrieval timed out");
                call.reject("SMS retrieval timed out (5 minutes)");
                break;

            default:
                Log.e(TAG, "Unknown status code: " + status.getStatusCode());
                call.reject("Unknown error: " + status.getStatusCode());
                break;
        }
    }
}
