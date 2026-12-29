package io.github.mindogo1.healthdash;

import android.app.Activity;
import android.os.Bundle;
import android.widget.ScrollView;
import android.widget.TextView;

/** Health Connect shows this behind "privacy policy", and does not ask for permissions without it. */
public class PrivacyActivity extends Activity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        TextView text = new TextView(this);
        int space = (int) (24 * getResources().getDisplayMetrics().density);
        text.setPadding(space, space * 3, space, space);
        text.setTextSize(17);
        text.setText(R.string.privacy);
        ScrollView page = new ScrollView(this);
        page.addView(text);
        setContentView(page);
    }
}
