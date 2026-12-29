// Note: This code is purely AI-generated.
package com.realmeparts;

import android.content.Context;

import androidx.preference.Preference;
import androidx.preference.Preference.OnPreferenceChangeListener;

import java.io.File;

/**
 * Toggles the OPPO touchpanel screen-off gesture proc nodes. The actual key handling is performed by
 * /vendor/bin/x2-gesture-service; disabling the nodes stops the touch driver from emitting gesture keys.
 */
public class ScreenOffGesturesSwitch implements OnPreferenceChangeListener {

    private static final String BASE = "/proc/touchpanel/";
    private static final String[] NODES = {
            "double_tap_enable", "up_arrow_enable", "down_arrow_enable",
            "left_arrow_enable", "right_arrow_enable", "double_swipe_enable",
            "up_swipe_enable", "down_swipe_enable", "left_swipe_enable",
            "right_swipe_enable", "letter_o_enable", "letter_w_enable",
            "letter_m_enable",
    };

    public static boolean isSupported() {
        return new File(BASE + "double_tap_enable").exists();
    }

    public static void apply(boolean enabled) {
        String value = enabled ? "1" : "0";
        for (String node : NODES) {
            String path = BASE + node;
            if (new File(path).exists()) {
                Utils.writeValue(path, value);
            }
        }
    }

    @Override
    public boolean onPreferenceChange(Preference preference, Object newValue) {
        apply((Boolean) newValue);
        return true;
    }
}
