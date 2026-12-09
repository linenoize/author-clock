package org.authorclock;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.text.Layout;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.StaticLayout;
import android.text.TextPaint;
import android.text.TextUtils;
import android.text.format.DateFormat;
import android.text.style.LeadingMarginSpan;
import android.text.style.MetricAffectingSpan;
import android.text.InputType;
import android.util.Log;
import android.view.View;
import android.view.WindowManager;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.HashMap;
import java.util.Locale;
import java.util.Properties;
import java.util.Random;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The whole clock: one full-screen view that shows a literary quote for the
 * current minute, with the book's cover and the weather.
 *
 * Quotes, covers, fonts and settings are packed into the APK's assets by
 * android/prepare_assets.py, so the only thing fetched at run time is weather.
 */
public class ClockActivity extends Activity {
    private static final String TAG = "AuthorClock";
    private static final long WEATHER_STALE_MS = 2 * 60 * 60 * 1000L;
    /** The on/off options in the long-press dialog, in the order shown, with a heading before some. */
    private static final String[][] OPTIONS = {
        {"#", "Screen"},
        {"portrait", "Portrait"},
        {"dark", "White text on black (LCD screens)"},
        {"flash", "Flash the screen each hour (e-ink)"},
        {"#", "Page"},
        {"drop_cap", "Large first letter (drop cap)"},
        {"hanging_quotes", "Quotation marks hang in the margin"},
        {"ornament", "Small ornament above the book's name"},
        {"show_time", "Small time in figures in the corner"},
        {"#", "Quotes"},
        {"no_repeats", "Don't repeat a quote until the others have had a turn"},
        {"literary_dates", "Authors' birthdays and bookish days"},
        {"night", "Quiet hours"},
    };
    private static final HashMap<String, String> TYPEFACE_NAMES = new HashMap<String, String>();
    static {
        TYPEFACE_NAMES.put("baskerville", "Baskerville");
        TYPEFACE_NAMES.put("garamond", "Garamond");
        TYPEFACE_NAMES.put("caslon", "Caslon");
    }

    private static final String OPENING_MARKS = "\u201c\u2018\"'";
    private static final int DROP_CAP_LINES = 3;
    private static final String[] MONTHS = {"JAN", "FEB", "MAR", "APR", "MAY", "JUN",
            "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"};
    private static final Pattern BORN = Pattern.compile("^(.+), born (\\d{3,4})$");

    /** One row of quotes.tsv. */
    private static final class Quote {
        String timeText = "", text = "", title = "", author = "", cover = "";
        boolean nsfw;
    }

    private final HashMap<String, ArrayList<Quote>> quotes = new HashMap<String, ArrayList<Quote>>();
    /** "MM-dd" -> literary lines for that day (birthdays, Bloomsday...). */
    private final HashMap<String, ArrayList<String>> dates = new HashMap<String, ArrayList<String>>();
    private SharedPreferences history;
    private float em = 1f;
    /** A minute of the day to show once instead of now (testing: am start --es time 07:00). */
    private int forcedMinute = -1;
    private final Random random = new Random();
    private final Handler handler = new Handler();
    private Properties settings = new Properties();
    /** Options given over adb (--ez drop_cap true); they win until the app restarts. */
    private final Properties overrides = new Properties();
    private SharedPreferences prefs;
    private String loadedTypeface = "";
    private ClockView view;
    private Typeface regular, bold, italic;

    private volatile boolean quotesLoaded;
    private String shownMinute = "";
    private Quote quote;
    private Bitmap cover;
    private boolean flashing;

    /** The latest weather: the numbers ("34° · H 38° L 27°") and its icon's name (or null). */
    private volatile String weather;
    private volatile String weatherIcon;
    private volatile long weatherAt;
    private volatile long weatherTriedAt;
    private volatile boolean weatherBusy;
    /** Goes up when the place or units change, so a forecast already on its way is dropped. */
    private volatile int weatherVersion;

    private final BroadcastReceiver tick = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            update();
        }
    };

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                | WindowManager.LayoutParams.FLAG_FULLSCREEN
                | WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED
                | WindowManager.LayoutParams.FLAG_DISMISS_KEYGUARD
                | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON);
        try {
            InputStream in = getAssets().open("settings.properties");
            settings.load(new InputStreamReader(in, "UTF-8"));
            in.close();
        } catch (Exception e) {
            Log.w(TAG, "no settings", e);
        }
        prefs = getPreferences(MODE_PRIVATE);
        history = getSharedPreferences("history", MODE_PRIVATE);
        loadTypeface();
        applyOrientation();
        applyExtras(getIntent());

        view = new ClockView(this);
        view.setOnLongClickListener(new View.OnLongClickListener() {
            @Override
            public boolean onLongClick(View v) {
                showOptions();
                return true;
            }
        });
        setContentView(view);

        new Thread(new Runnable() {
            @Override
            public void run() {
                loadQuotes();
                quotesLoaded = true;
                handler.post(new Runnable() {
                    @Override
                    public void run() {
                        update();
                    }
                });
            }
        }).start();
    }

    /**
     * For trying things out over adb, e.g.
     *   adb shell am start -n org.authorclock/.ClockActivity --es time 07:00 --ez drop_cap true
     * shows the 07:00 quote until the minute next changes, with a drop cap until restart.
     */
    private void applyExtras(Intent intent) {
        if (intent == null) {
            return;
        }
        for (String[] option : OPTIONS) {
            if (!option[0].equals("#") && intent.hasExtra(option[0])) {
                overrides.setProperty(option[0], String.valueOf(intent.getBooleanExtra(option[0], false)));
            }
        }
        String time = intent.getStringExtra("time");
        if (time != null && time.matches("\\d{1,2}:\\d{2}")) {
            String[] parts = time.split(":");
            forcedMinute = (Integer.parseInt(parts[0]) % 24) * 60 + Integer.parseInt(parts[1]) % 60;
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        applyExtras(intent); // onResume follows and redraws
    }

    @Override
    protected void onResume() {
        super.onResume();
        IntentFilter filter = new IntentFilter(Intent.ACTION_TIME_TICK);
        filter.addAction(Intent.ACTION_TIME_CHANGED);
        filter.addAction(Intent.ACTION_TIMEZONE_CHANGED);
        registerReceiver(tick, filter);
        hideSystemBars();
        update();
    }

    @Override
    protected void onPause() {
        unregisterReceiver(tick);
        super.onPause();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            hideSystemBars();
        }
    }

    private void hideSystemBars() {
        if (Build.VERSION.SDK_INT >= 19) {
            // HIDE_NAVIGATION | FULLSCREEN | IMMERSIVE_STICKY | the three LAYOUT_ flags
            getWindow().getDecorView().setSystemUiVisibility(0x2 | 0x4 | 0x1000 | 0x100 | 0x200 | 0x400);
        } else if (Build.VERSION.SDK_INT >= 14) {
            getWindow().getDecorView().setSystemUiVisibility(0x1); // LOW_PROFILE
        }
    }

    // --- options (long-press the screen) ---

    private boolean flag(String key) {
        return "true".equals(settings.getProperty(key, "false"));
    }

    private int number(String key, int fallback) {
        try {
            return Integer.parseInt(settings.getProperty(key, "").trim());
        } catch (NumberFormatException e) {
            return fallback;
        }
    }

    /** Quiet hours, from night_start to night_end (minutes of the day; may run past midnight). */
    private boolean isNight(int minuteOfDay) {
        int start = number("night_start", -1), end = number("night_end", -1);
        if (!option("night") || start < 0 || end < 0 || start == end) {
            return false;
        }
        return start < end ? minuteOfDay >= start && minuteOfDay < end
                : minuteOfDay >= start || minuteOfDay < end;
    }

    /** An on/off option: from adb for now, else as set on the device, else as built from config.toml. */
    private boolean option(String key) {
        String forced = overrides.getProperty(key);
        if (forced != null) {
            return "true".equals(forced);
        }
        return prefs.getBoolean(key, flag(key));
    }

    private String typefaceName() {
        String name = prefs.getString("typeface", settings.getProperty("typeface", "baskerville"));
        return settings.getProperty("font_" + name) == null ? "baskerville" : name;
    }

    /** Loads the chosen typeface's three styles (fonts/<Prefix>-Regular.ttf ...). */
    private void loadTypeface() {
        String name = typefaceName();
        if (name.equals(loadedTypeface)) {
            return;
        }
        String prefix = settings.getProperty("font_" + name, "LibreBaskerville");
        try {
            Typeface r = Typeface.createFromAsset(getAssets(), "fonts/" + prefix + "-Regular.ttf");
            Typeface b = Typeface.createFromAsset(getAssets(), "fonts/" + prefix + "-Bold.ttf");
            Typeface i = Typeface.createFromAsset(getAssets(), "fonts/" + prefix + "-Italic.ttf");
            regular = r;
            bold = b;
            italic = i;
            em = Float.parseFloat(settings.getProperty("font_scale_" + name, "1"));
        } catch (RuntimeException e) {
            Log.w(TAG, "typeface " + name + " missing", e);
            if (regular == null) {
                regular = Typeface.SERIF;
                bold = Typeface.create(Typeface.SERIF, Typeface.BOLD);
                italic = Typeface.create(Typeface.SERIF, Typeface.ITALIC);
            }
        }
        loadedTypeface = name;
    }

    private static String clockTime(int minuteOfDay) {
        return String.format(Locale.US, "%02d:%02d", minuteOfDay / 60, minuteOfDay % 60);
    }

    /** One button per packed typeface, each name set in its own letters. Tagged "typefaces". */
    private RadioGroup typefaceChoice(Context themed) {
        RadioGroup group = new RadioGroup(themed);
        group.setTag("typefaces");
        String current = typefaceName();
        String[] names = settings.getProperty("typefaces", "baskerville").split(",");
        for (int i = 0; i < names.length; i++) {
            String prefix = settings.getProperty("font_" + names[i]);
            if (prefix == null) {
                continue;
            }
            RadioButton button = new RadioButton(themed);
            button.setId(1000 + i);
            button.setTag(names[i]);
            String shown = TYPEFACE_NAMES.get(names[i]);
            button.setText(shown == null ? names[i] : shown);
            try {
                button.setTypeface(Typeface.createFromAsset(getAssets(), "fonts/" + prefix + "-Regular.ttf"));
                float scale = Float.parseFloat(settings.getProperty("font_scale_" + names[i], "1"));
                button.setTextSize(android.util.TypedValue.COMPLEX_UNIT_PX, button.getTextSize() * scale);
            } catch (RuntimeException e) {
                // keep the dialog's own font
            }
            group.addView(button);
            if (names[i].equals(current)) {
                group.check(button.getId());
            }
        }
        return group;
    }

    private TextView heading(Context themed, String text, int pad) {
        TextView view = new TextView(themed);
        view.setText(text);
        view.setTypeface(Typeface.DEFAULT_BOLD);
        view.setPadding(0, pad, 0, pad / 4);
        return view;
    }

    private void applyOrientation() {
        setRequestedOrientation(option("portrait")
                ? ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
                : ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE);
    }

    private void showOptions() {
        int pad = (int) (12 * getResources().getDisplayMetrics().density);
        AlertDialog.Builder builder = new AlertDialog.Builder(this);
        Context themed = Build.VERSION.SDK_INT >= 11 ? builder.getContext() : this;
        LinearLayout box = new LinearLayout(themed);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(2 * pad, 0, 2 * pad, pad);

        final HashMap<String, CheckBox> boxes = new HashMap<String, CheckBox>();
        for (String[] option : OPTIONS) {
            if (option[0].equals("#")) {
                box.addView(heading(themed, option[1], pad));
                if (option[1].equals("Page")) {
                    box.addView(typefaceChoice(themed));
                }
                continue;
            }
            String label = option[1];
            if (option[0].equals("night")) {
                label += ", " + clockTime(number("night_start", 22 * 60)) + " to "
                        + clockTime(number("night_end", 7 * 60))
                        + ": a new quote every " + number("night_refresh_minutes", 5) + " minutes";
            }
            CheckBox check = new CheckBox(themed);
            check.setText(label);
            check.setChecked(option(option[0]));
            box.addView(check);
            boxes.put(option[0], check);
        }
        final RadioGroup typefaces = (RadioGroup) box.findViewWithTag("typefaces");
        // Kept to about half the screen's height: on the Nook a taller list pushes the dialog's
        // buttons off the screen, and its title under the status bar.
        ScrollView scroll = new ScrollView(themed) {
            @Override
            protected void onMeasure(int widthSpec, int heightSpec) {
                int most = Math.round(getResources().getDisplayMetrics().heightPixels * 0.5f);
                if (MeasureSpec.getMode(heightSpec) != MeasureSpec.UNSPECIFIED) {
                    most = Math.min(most, MeasureSpec.getSize(heightSpec));
                }
                super.onMeasure(widthSpec, MeasureSpec.makeMeasureSpec(most, MeasureSpec.AT_MOST));
            }
        };
        scroll.addView(box);

        builder.setTitle("Author Clock")
                .setView(scroll)
                .setPositiveButton("OK", new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        SharedPreferences.Editor editor = prefs.edit();
                        for (String key : boxes.keySet()) {
                            editor.putBoolean(key, boxes.get(key).isChecked());
                            overrides.remove(key);
                        }
                        View picked = typefaces.findViewById(typefaces.getCheckedRadioButtonId());
                        if (picked != null) {
                            editor.putString("typeface", (String) picked.getTag());
                        }
                        editor.commit();
                        loadTypeface();
                        applyOrientation();
                        update(); // quiet hours may change which quote is due
                        view.invalidate();
                    }
                })
                .setNegativeButton("Cancel", null)
                .setNeutralButton("Weather\u2026", new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        showWeatherOptions();
                    }
                })
                .show();
    }

    /** A weather setting: what was chosen on the device, else what the app was built with. */
    private String weatherSetting(String key) {
        return prefs.getString(key, settings.getProperty(key, ""));
    }

    private void showWeatherOptions() {
        final String current = weatherSetting("latitude").length() == 0 ? "" : weatherSetting("place");
        int pad = (int) (16 * getResources().getDisplayMetrics().density);
        AlertDialog.Builder builder = new AlertDialog.Builder(this);
        // Views made with the dialog's own theme get text colours that show on its background.
        Context themed = Build.VERSION.SDK_INT >= 11 ? builder.getContext() : this;
        LinearLayout box = new LinearLayout(themed);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(pad, pad / 2, pad, 0);
        TextView label = new TextView(themed);
        label.setText("Town and state, or ZIP code, for example \"Portland Maine\". Leave empty for no weather.");
        box.addView(label);
        final EditText place = new EditText(themed);
        place.setSingleLine(true);
        place.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_WORDS
                | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        place.setText(current);
        place.setSelection(current.length());
        box.addView(place);
        final CheckBox celsius = new CheckBox(themed);
        celsius.setText("Celsius");
        celsius.setChecked("celsius".equals(weatherSetting("units")));
        box.addView(celsius);
        AlertDialog dialog = builder
                .setTitle("Weather")
                .setView(box)
                .setPositiveButton("Save", new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface d, int which) {
                        String typed = place.getText().toString().trim();
                        ((android.view.inputmethod.InputMethodManager) getSystemService(INPUT_METHOD_SERVICE))
                                .hideSoftInputFromWindow(place.getWindowToken(), 0);
                        SharedPreferences.Editor editor = prefs.edit();
                        editor.putString("units", celsius.isChecked() ? "celsius" : "fahrenheit");
                        if (typed.length() == 0) {
                            editor.putString("latitude", "").putString("longitude", "").putString("place", "");
                        }
                        editor.commit();
                        weatherChanged();
                        if (typed.length() > 0 && !typed.equals(current)) {
                            lookUpPlace(typed);
                        }
                    }
                })
                .setNegativeButton("Cancel", null)
                .create();
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_VISIBLE);
        dialog.show();
    }

    /** Forget the forecast on screen and ask for a new one. */
    private void weatherChanged() {
        weatherVersion++;
        weather = null;
        weatherAt = 0;
        weatherTriedAt = 0;
        view.invalidate();
        refreshWeather();
    }

    private void lookUpPlace(final String typed) {
        final AlertDialog status = new AlertDialog.Builder(this)
                .setTitle("Weather")
                .setMessage("Looking up " + typed + "\u2026")
                .setPositiveButton("OK", null)
                .show();
        new Thread(new Runnable() {
            @Override
            public void run() {
                String message;
                try {
                    final String[] found = geocode(typed);
                    if (found == null) {
                        message = "No place found for \"" + typed + "\". The weather was left as it was.";
                    } else {
                        prefs.edit().putString("latitude", found[0]).putString("longitude", found[1])
                                .putString("place", found[2]).commit();
                        message = "Weather set to " + found[2] + ".";
                    }
                } catch (Exception e) {
                    Log.w(TAG, "place lookup failed: " + e);
                    message = "Could not look the place up. Is Wi-Fi connected? The weather was left as it was.";
                }
                final String result = message;
                handler.post(new Runnable() {
                    @Override
                    public void run() {
                        if (status.isShowing()) {
                            status.setMessage(result);
                        }
                        weatherChanged();
                    }
                });
            }
        }).start();
    }

    private static final HashMap<String, String> STATES = new HashMap<String, String>();
    static {
        String all = "al=alabama,ak=alaska,az=arizona,ar=arkansas,ca=california,co=colorado,ct=connecticut,"
                + "de=delaware,dc=district of columbia,fl=florida,ga=georgia,hi=hawaii,id=idaho,il=illinois,"
                + "in=indiana,ia=iowa,ks=kansas,ky=kentucky,la=louisiana,me=maine,md=maryland,"
                + "ma=massachusetts,mi=michigan,mn=minnesota,ms=mississippi,mo=missouri,mt=montana,"
                + "ne=nebraska,nv=nevada,nh=new hampshire,nj=new jersey,nm=new mexico,ny=new york,"
                + "nc=north carolina,nd=north dakota,oh=ohio,ok=oklahoma,or=oregon,pa=pennsylvania,"
                + "ri=rhode island,sc=south carolina,sd=south dakota,tn=tennessee,tx=texas,ut=utah,"
                + "vt=vermont,va=virginia,wa=washington,wv=west virginia,wi=wisconsin,wy=wyoming";
        for (String pair : all.split(",")) {
            STATES.put(pair.substring(0, 2), pair.substring(3));
        }
    }

    /**
     * Look a place up with Open-Meteo -> {latitude, longitude, "Town, State"}, or null if unknown.
     * The service matches on the town name (or ZIP code) alone, so the rest of what was typed
     * ("Maine", "ME", a ZIP code) is used to choose among the towns it returns.
     */
    private static String[] geocode(String typed) throws Exception {
        String name = typed, hint = "";
        int comma = typed.indexOf(',');
        if (comma >= 0) {
            name = typed.substring(0, comma);
            hint = typed.substring(comma + 1);
        }
        name = name.trim();
        if (comma < 0) {
            // "Portland ME 04101": a ZIP code or state at the end is a hint, not part of the town's name.
            while (true) {
                String[] w = name.split(" +");
                int n = w.length;
                String last = w[n - 1].toLowerCase(Locale.US);
                int take = 0;
                if (n > 2 && STATES.containsValue(w[n - 2].toLowerCase(Locale.US) + " " + last)) {
                    take = 2;
                } else if (n > 1 && (STATES.containsKey(last) || STATES.containsValue(last)
                        || last.matches("[0-9]{5}"))) {
                    take = 1;
                }
                if (take == 0) {
                    break;
                }
                for (int i = n - 1; i >= n - take; i--) {
                    hint = w[i] + " " + hint;
                }
                name = name.substring(0, name.lastIndexOf(w[n - take])).trim();
            }
        }
        // "Hiawassee GA 30546" has no comma: move words from the end into the hint until a town matches.
        for (int attempt = 0; attempt < 3 && name.length() > 0; attempt++) {
            String url = "http://geocoding-api.open-meteo.com/v1/search?count=10&language=en&format=json&name="
                    + URLEncoder.encode(name, "UTF-8");
            JSONArray results = new JSONObject(fetch(url)).optJSONArray("results");
            if (results != null && results.length() > 0) {
                String[] words = hint.toLowerCase(Locale.US).replace(',', ' ').trim().split("\\s+");
                JSONObject best = null;
                int bestScore = -1;
                for (int i = 0; i < results.length(); i++) {
                    int score = placeScore(results.getJSONObject(i), words);
                    if (score > bestScore) { // the first (most relevant) wins ties
                        bestScore = score;
                        best = results.getJSONObject(i);
                    }
                }
                String label = best.optString("name");
                String region = best.optString("admin1");
                if (region.length() == 0) {
                    region = best.optString("country");
                }
                if (region.length() > 0) {
                    label += ", " + region;
                }
                return new String[] {
                    String.valueOf(best.getDouble("latitude")), String.valueOf(best.getDouble("longitude")), label};
            }
            int space = name.lastIndexOf(' ');
            if (comma >= 0 || space < 0) {
                break;
            }
            hint = name.substring(space + 1) + " " + hint;
            name = name.substring(0, space).trim();
        }
        return null;
    }

    private static int placeScore(JSONObject result, String[] words) {
        String region = result.optString("admin1").toLowerCase(Locale.US);
        String county = result.optString("admin2").toLowerCase(Locale.US);
        String country = result.optString("country").toLowerCase(Locale.US);
        String code = result.optString("country_code").toLowerCase(Locale.US);
        String postcodes = String.valueOf(result.optJSONArray("postcodes"));
        int score = 0;
        for (String word : words) {
            if (word.length() == 0) {
                continue;
            }
            if (word.equals(code) || (STATES.containsKey(word) && STATES.get(word).equals(region))) {
                score++;
            } else if (Character.isDigit(word.charAt(0))) {
                score += postcodes.contains("\"" + word + "\"") ? 1 : 0;
            } else if (word.length() > 2
                    && (region.contains(word) || county.contains(word) || country.contains(word))) {
                score++;
            }
        }
        return score;
    }

    // --- quotes ---

    private void loadQuotes() {
        try {
            BufferedReader reader = new BufferedReader(
                    new InputStreamReader(getAssets().open("quotes.tsv"), "UTF-8"), 65536);
            String line;
            while ((line = reader.readLine()) != null) {
                String[] f = line.split("\t", -1);
                if (f.length < 6) {
                    continue;
                }
                Quote q = new Quote();
                q.timeText = f[1];
                q.text = f[2].replace("\\n", "\n");
                q.title = f[3];
                q.author = f[4];
                q.cover = f[5];
                q.nsfw = f.length > 6 && "1".equals(f[6]);
                ArrayList<Quote> list = quotes.get(f[0]);
                if (list == null) {
                    list = new ArrayList<Quote>();
                    quotes.put(f[0], list);
                }
                list.add(q);
            }
            reader.close();
        } catch (Exception e) {
            Log.e(TAG, "could not load quotes", e);
        }
        try {
            BufferedReader reader = new BufferedReader(
                    new InputStreamReader(getAssets().open("dates.csv"), "UTF-8"));
            String line;
            while ((line = reader.readLine()) != null) {
                line = line.trim();
                int bar = line.indexOf('|');
                if (line.startsWith("#") || bar != 5 || bar == line.length() - 1) {
                    continue;
                }
                ArrayList<String> list = dates.get(line.substring(0, 5));
                if (list == null) {
                    list = new ArrayList<String>();
                    dates.put(line.substring(0, 5), list);
                }
                list.add(line.substring(6).trim());
            }
            reader.close();
        } catch (Exception e) {
            Log.i(TAG, "no literary dates: " + e);
        }
    }

    /**
     * Picks one of `candidates` (positions in the minute's list). With no_repeats
     * a quote is not shown again at its minute until the others have had a turn.
     */
    private int choose(String minuteKey, ArrayList<Integer> candidates) {
        if (!option("no_repeats")) {
            return candidates.get(random.nextInt(candidates.size()));
        }
        ArrayList<Integer> seen = new ArrayList<Integer>();
        for (String part : history.getString(minuteKey, "").split(",")) {
            try {
                Integer index = Integer.valueOf(part);
                if (candidates.contains(index) && !seen.contains(index)) {
                    seen.add(index);
                }
            } catch (NumberFormatException e) {
                // empty or damaged entry
            }
        }
        ArrayList<Integer> fresh = new ArrayList<Integer>(candidates);
        fresh.removeAll(seen);
        if (fresh.isEmpty()) { // everything has had a turn: start over, but not with the last one
            Integer last = seen.isEmpty() ? null : seen.get(seen.size() - 1);
            seen.clear();
            fresh.addAll(candidates);
            if (last != null && candidates.size() > 1) {
                seen.add(last);
                fresh.remove(last);
            }
        }
        Integer choice = fresh.get(random.nextInt(fresh.size()));
        seen.add(choice);
        history.edit().putString(minuteKey, TextUtils.join(",", seen)).commit();
        return choice;
    }

    private static Quote fallback(int hour, int minute) {
        String period = hour < 12 ? "in the morning" : hour < 17 ? "in the afternoon"
                : hour < 21 ? "in the evening" : "at night";
        Quote q = new Quote();
        q.timeText = String.format(Locale.US, "%d:%02d %s", hour % 12 == 0 ? 12 : hour % 12, minute, period);
        q.text = "It is " + q.timeText + ", a minute no author in this collection has written about.";
        return q;
    }

    /** Called every minute (and whenever the screen comes back). */
    private void update() {
        if (!quotesLoaded) {
            return;
        }
        Calendar now = Calendar.getInstance();
        int minuteOfDay = now.get(Calendar.HOUR_OF_DAY) * 60 + now.get(Calendar.MINUTE);
        boolean night = isNight(minuteOfDay);
        if (forcedMinute >= 0) {
            minuteOfDay = forcedMinute;
            night = false;
            forcedMinute = -1;
            shownMinute = "";
        }
        // At night the quote only changes every few minutes.
        int step = night ? Math.max(1, number("night_refresh_minutes", 1)) : 1;
        int slot = minuteOfDay - minuteOfDay % step;
        int hour = slot / 60, minute = slot % 60;
        String key = String.format(Locale.US, "%02d:%02d", hour, minute);
        refreshWeather();
        if (key.equals(shownMinute)) {
            view.invalidate();
            return;
        }
        boolean first = shownMinute.length() == 0;
        shownMinute = key;
        ArrayList<Quote> list = quotes.get(key);
        ArrayList<Integer> candidates = new ArrayList<Integer>();
        boolean sfwOnly = night && flag("night_skip_nsfw");
        for (int i = 0; list != null && i < list.size(); i++) {
            if (!(sfwOnly && list.get(i).nsfw)) {
                candidates.add(i);
            }
        }
        quote = candidates.isEmpty() ? fallback(hour, minute) : list.get(choose(key, candidates));
        cover = null;
        if (quote.cover.length() > 0) {
            try {
                InputStream in = getAssets().open("covers/" + quote.cover);
                cover = BitmapFactory.decodeStream(in);
                in.close();
            } catch (Exception e) {
                cover = null;
            }
        }
        if (option("flash") && minute == 0 && !first && (!night || flag("night_flash"))) {
            // An e-ink panel builds up ghosting; a black frame, then the page, clears it.
            flashing = true;
            view.invalidate();
            handler.postDelayed(new Runnable() {
                @Override
                public void run() {
                    flashing = false;
                    view.invalidate();
                }
            }, 700);
        } else {
            view.invalidate();
        }
    }

    // --- weather ---

    private void refreshWeather() {
        final String latitude = weatherSetting("latitude");
        final String longitude = weatherSetting("longitude");
        final String units = weatherSetting("units").length() == 0 ? "fahrenheit" : weatherSetting("units");
        final int version = weatherVersion;
        if (latitude.length() == 0 || longitude.length() == 0 || weatherBusy) {
            return;
        }
        long now = System.currentTimeMillis();
        long every = Long.parseLong(settings.getProperty("weather_refresh_minutes", "20")) * 60000L;
        // After a failure try again in a minute; otherwise wait the full interval.
        long wait = weatherAt >= weatherTriedAt ? every : 60000L;
        if (weatherTriedAt != 0 && now - weatherTriedAt < wait) {
            return;
        }
        weatherBusy = true;
        weatherTriedAt = now;
        new Thread(new Runnable() {
            @Override
            public void run() {
                try {
                    // Plain http on purpose: old Android cannot verify today's https certificates.
                    String url = "http://api.open-meteo.com/v1/forecast?latitude=" + latitude
                            + "&longitude=" + longitude
                            + "&current=temperature_2m,weather_code,is_day"
                            + "&daily=temperature_2m_max,temperature_2m_min"
                            + "&temperature_unit=" + units
                            + "&timezone=auto&forecast_days=1";
                    String[] summary = summarise(new JSONObject(fetch(url)));
                    if (version == weatherVersion) {
                        weatherIcon = summary[0];
                        weather = summary[1];
                        weatherAt = System.currentTimeMillis();
                        view.postInvalidate();
                    }
                } catch (Exception e) {
                    Log.w(TAG, "weather failed: " + e);
                } finally {
                    weatherBusy = false;
                    if (version != weatherVersion) { // the place changed meanwhile: fetch for the new one
                        handler.post(new Runnable() {
                            @Override
                            public void run() {
                                refreshWeather();
                            }
                        });
                    }
                }
            }
        }).start();
    }

    private static String fetch(String address) throws Exception {
        HttpURLConnection connection = (HttpURLConnection) new URL(address).openConnection();
        connection.setConnectTimeout(20000);
        connection.setReadTimeout(20000);
        connection.setRequestProperty("User-Agent", "author-clock/1.0");
        try {
            InputStream in = connection.getInputStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buffer = new byte[4096];
            int count;
            while ((count = in.read(buffer)) > 0) {
                out.write(buffer, 0, count);
            }
            in.close();
            return out.toString("UTF-8");
        } finally {
            connection.disconnect();
        }
    }

    /** The icon for a WMO weather code, as in authorclock/weather.py; "clear" and "partly" get -day or -night. */
    private static String icon(int code) {
        switch (code) {
            case 0: return "clear";
            case 1: case 2: return "partly";
            case 3: return "cloud";
            case 45: case 48: return "fog";
            case 51: case 53: case 55: return "drizzle";
            case 56: case 57: case 66: case 67: return "sleet";
            case 61: case 63: case 65: case 80: case 81: case 82: return "rain";
            case 71: case 73: case 75: case 77: case 85: case 86: return "snow";
            case 95: case 96: case 99: return "storm";
            default: return null;
        }
    }

    /** -> {icon name or null, "34° · H 38° L 27°"} */
    private static String[] summarise(JSONObject data) throws Exception {
        JSONObject current = data.getJSONObject("current");
        String text = Math.round(current.getDouble("temperature_2m")) + "°";
        String icon = icon(current.optInt("weather_code", -1));
        if ("clear".equals(icon) || "partly".equals(icon)) {
            icon += current.optInt("is_day", 1) == 0 ? "-night" : "-day";
        }
        JSONObject daily = data.optJSONObject("daily");
        if (daily != null) {
            JSONArray highs = daily.optJSONArray("temperature_2m_max");
            JSONArray lows = daily.optJSONArray("temperature_2m_min");
            if (highs != null && lows != null && highs.length() > 0 && lows.length() > 0
                    && !highs.isNull(0) && !lows.isNull(0)) {
                text += " · H " + Math.round(highs.getDouble(0)) + "° L "
                        + Math.round(lows.getDouble(0)) + "°";
            }
        }
        return new String[] {icon, text};
    }

    // --- drawing ---

    /** Draws a run of text in one of the bundled font files. */
    private static final class FontSpan extends MetricAffectingSpan {
        private final Typeface typeface;

        FontSpan(Typeface typeface) {
            this.typeface = typeface;
        }

        @Override
        public void updateDrawState(TextPaint paint) {
            paint.setTypeface(typeface);
        }

        @Override
        public void updateMeasureState(TextPaint paint) {
            paint.setTypeface(typeface);
        }
    }

    /** Indents the first lines of the quote and draws a large initial letter beside them. */
    private static final class DropCapSpan implements LeadingMarginSpan.LeadingMarginSpan2 {
        private final String letter;
        private final TextPaint paint;
        private final int margin;
        private final int offset;

        DropCapSpan(String letter, TextPaint paint, int margin, int offset) {
            this.letter = letter;
            this.paint = paint;
            this.margin = margin;
            this.offset = offset;
        }

        @Override
        public int getLeadingMarginLineCount() {
            return DROP_CAP_LINES;
        }

        @Override
        public int getLeadingMargin(boolean first) {
            return first ? margin : 0;
        }

        @Override
        public void drawLeadingMargin(Canvas canvas, Paint p, int x, int dir, int top, int baseline,
                int bottom, CharSequence text, int start, int end, boolean first, Layout layout) {
            if (start == 0 && layout.getLineCount() >= DROP_CAP_LINES) {
                canvas.drawText(letter, x + offset, layout.getLineBaseline(DROP_CAP_LINES - 1), paint);
            }
        }
    }

    /**
     * Draws the small pictograms of authorclock/render.py (draw_icon): weather and
     * the calendar page. Coordinates are fractions of the icon's height.
     */
    private static final class Pen {
        final Canvas canvas;
        final float x, y, h, t;
        final int ink, paper;
        final Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
        final Paint stroke = new Paint(Paint.ANTI_ALIAS_FLAG);

        Pen(Canvas canvas, float x, float y, float h, int ink, int paper) {
            this.canvas = canvas;
            this.x = x;
            this.y = y;
            this.h = h;
            this.ink = ink;
            this.paper = paper;
            t = Math.max(1f, h * 0.075f) / h;
            stroke.setStyle(Paint.Style.STROKE);
            stroke.setStrokeWidth(t * h);
            stroke.setStrokeCap(Paint.Cap.ROUND);
            stroke.setColor(ink);
        }

        void disc(float cx, float cy, float r, int colour) {
            fill.setColor(colour);
            canvas.drawCircle(x + cx * h, y + cy * h, r * h, fill);
        }

        void ring(float cx, float cy, float r) {
            canvas.drawCircle(x + cx * h, y + cy * h, r * h, stroke);
        }

        void line(float x1, float y1, float x2, float y2) {
            canvas.drawLine(x + x1 * h, y + y1 * h, x + x2 * h, y + y2 * h, stroke);
        }

        void sun(float cx, float cy, float r) {
            ring(cx, cy, r);
            for (int step = 0; step < 8; step++) {
                double angle = step * Math.PI / 4;
                float dx = (float) Math.cos(angle), dy = (float) Math.sin(angle);
                line(cx + dx * r * 1.55f, cy + dy * r * 1.55f, cx + dx * r * 2.05f, cy + dy * r * 2.05f);
            }
        }

        void moon(float cx, float cy, float r) {
            disc(cx, cy, r, ink);
            disc(cx + r * 0.45f, cy - r * 0.35f, r * 0.85f, paper);
        }

        /** Three circles on a flat base: in ink a stroke larger, then in paper, leaving the outline. */
        void cloud(float cx, float cy, float w) {
            float[][] parts = {{-0.28f, 0.06f, 0.17f}, {-0.03f, -0.08f, 0.26f}, {0.25f, 0.04f, 0.19f}};
            for (int pass = 0; pass < 2; pass++) {
                float grow = pass == 0 ? t : 0;
                int colour = pass == 0 ? ink : paper;
                for (float[] part : parts) {
                    disc(cx + part[0] * w, cy + part[1] * w, part[2] * w + grow, colour);
                }
                fill.setColor(colour);
                canvas.drawRect(x + (cx - 0.28f * w) * h, y + cy * h,
                        x + (cx + 0.25f * w) * h, y + (cy + 0.23f * w + grow) * h, fill);
            }
        }

        void polygon(float[] points) {
            Path path = new Path();
            path.moveTo(x + points[0] * h, y + points[1] * h);
            for (int i = 2; i < points.length; i += 2) {
                path.lineTo(x + points[i] * h, y + points[i + 1] * h);
            }
            path.close();
            fill.setColor(ink);
            canvas.drawPath(path, fill);
        }
    }

    /** Draws icon `name` `h` pixels tall with its top-left at (x, y); returns its width. */
    private float drawIcon(Canvas canvas, String name, float x, float y, float h, int ink, int paper,
            Calendar day) {
        Pen pen = new Pen(canvas, x, y, h, ink, paper);
        if (name.equals("calendar")) {
            float w = h * 0.86f, half = pen.t * h / 2f, radius = 0.12f * h;
            canvas.drawRoundRect(new RectF(x + half, y + half, x + w - half, y + h - half),
                    radius, radius, pen.stroke);
            pen.fill.setColor(ink);
            canvas.drawRoundRect(new RectF(x, y, x + w, y + 0.36f * h), radius, radius, pen.fill);
            canvas.drawRect(x, y + 0.2f * h, x + w, y + 0.36f * h, pen.fill);
            TextPaint text = new TextPaint(Paint.ANTI_ALIAS_FLAG);
            text.setTypeface(bold);
            text.setTextAlign(Paint.Align.CENTER);
            text.setTextSize(0.25f * h);
            text.setColor(paper);
            Paint.FontMetrics m = text.getFontMetrics();
            canvas.drawText(MONTHS[day.get(Calendar.MONTH)], x + w / 2f,
                    y + 0.19f * h - (m.ascent + m.descent) / 2f, text);
            text.setTextSize(0.46f * h);
            text.setColor(ink);
            m = text.getFontMetrics();
            canvas.drawText(String.valueOf(day.get(Calendar.DAY_OF_MONTH)), x + w / 2f,
                    y + 0.68f * h - (m.ascent + m.descent) / 2f, text);
            return w;
        }
        if (name.equals("clear-day")) {
            pen.sun(0.5f, 0.5f, 0.19f);
        } else if (name.equals("clear-night")) {
            pen.moon(0.5f, 0.5f, 0.3f);
        } else if (name.startsWith("partly")) {
            if (name.equals("partly-day")) {
                pen.sun(0.35f, 0.37f, 0.14f);
            } else {
                pen.moon(0.3f, 0.3f, 0.27f);
            }
            pen.cloud(0.6f, 0.62f, 0.68f);
        } else if (name.equals("cloud")) {
            pen.cloud(0.5f, 0.55f, 0.95f);
        } else if (name.equals("fog")) {
            pen.cloud(0.5f, 0.36f, 0.8f);
            pen.line(0.18f, 0.7f, 0.82f, 0.7f);
            pen.line(0.3f, 0.86f, 0.7f, 0.86f);
        } else {
            pen.cloud(0.5f, 0.33f, 0.8f);
            if (name.equals("storm")) {
                pen.polygon(new float[] {0.58f, 0.5f, 0.33f, 0.78f, 0.49f, 0.78f, 0.4f, 1.0f,
                        0.71f, 0.68f, 0.54f, 0.68f, 0.66f, 0.5f});
            }
            float[] xs = {0.28f, 0.5f, 0.72f};
            for (int i = 0; i < 3; i++) {
                float cx = xs[i];
                if (name.equals("snow") || (name.equals("sleet") && i == 1)) {
                    pen.disc(cx, i != 1 ? 0.7f : 0.88f, 0.075f, ink);
                } else if (name.equals("drizzle")) {
                    pen.line(cx + 0.04f, 0.64f, cx - 0.02f, 0.74f);
                    pen.line(cx, 0.84f, cx - 0.06f, 0.94f);
                } else if (!name.equals("storm")) {
                    pen.line(cx + 0.07f, 0.62f, cx - 0.07f, 0.92f);
                }
            }
        }
        return h;
    }

    private final class ClockView extends View {
        private final Paint bitmapPaint = new Paint(Paint.FILTER_BITMAP_FLAG);

        ClockView(Context context) {
            super(context);
            setLongClickable(true);
        }

        private TextPaint paint(float size, int colour) {
            TextPaint paint = new TextPaint(Paint.ANTI_ALIAS_FLAG | Paint.SUBPIXEL_TEXT_FLAG);
            paint.setTypeface(regular);
            paint.setTextSize(size);
            paint.setColor(colour);
            return paint;
        }

        private StaticLayout layout(CharSequence text, TextPaint paint, int width, Layout.Alignment align) {
            return new StaticLayout(text, paint, Math.max(1, width), align, 1.0f, paint.getTextSize() * 0.12f, false);
        }

        /**
         * Lays the quote out at one font size. `hang` is how far an opening quotation
         * mark at the start of a paragraph sticks out to the left; the layout is that
         * much wider and is drawn that much further left, so the letters line up.
         */
        private StaticLayout quoteLayout(float size, int ink, int boxWidth, int hang, boolean dropCap) {
            TextPaint paint = paint(size, ink);
            String body = dropCap ? quote.text.substring(1) : quote.text;
            SpannableStringBuilder text = new SpannableStringBuilder(body);
            int at = indexOfIgnoreCase(body, quote.timeText);
            if (at >= 0) {
                text.setSpan(new FontSpan(bold), at, at + quote.timeText.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            }
            int firstEnd = body.indexOf('\n') < 0 ? body.length() : body.indexOf('\n') + 1;
            if (hang > 0) {
                int start = 0;
                while (start < body.length()) {
                    int next = body.indexOf('\n', start);
                    int end = next < 0 ? body.length() : next + 1;
                    boolean hangs = OPENING_MARKS.indexOf(body.charAt(start)) >= 0;
                    int mark = hangs ? Math.min(hang, Math.round(paint.measureText(body, start, start + 1))) : 0;
                    text.setSpan(new LeadingMarginSpan.Standard(hang - mark, hang), start, end,
                            Spanned.SPAN_PARAGRAPH);
                    start = end;
                }
            }
            if (dropCap) {
                Paint.FontMetrics metrics = paint.getFontMetrics();
                float lineHeight = metrics.descent - metrics.ascent + size * 0.12f;
                Rect bounds = new Rect();
                paint.getTextBounds("H", 0, 1, bounds);
                float capHeight = Math.max(1, bounds.height());
                TextPaint big = paint(size * ((DROP_CAP_LINES - 1) * lineHeight + capHeight) / capHeight, ink);
                String letter = quote.text.substring(0, 1);
                int margin = Math.round(big.measureText(letter) + size * 0.18f);
                text.setSpan(new DropCapSpan(letter, big, margin, 0), 0, firstEnd, Spanned.SPAN_PARAGRAPH);
            }
            return layout(text, paint, boxWidth + hang, Layout.Alignment.ALIGN_NORMAL);
        }

        /** Largest font size at which the quote fits the box; null if a drop cap does not suit it. */
        private StaticLayout fit(int ink, float scale, int boxWidth, int boxHeight, int hang, boolean dropCap) {
            int low = Math.round(18 * scale * em), high = Math.round(64 * scale * em);
            StaticLayout best = null;
            while (low <= high) {
                int size = (low + high) / 2;
                StaticLayout attempt = quoteLayout(size, ink, boxWidth, hang, dropCap);
                if (attempt.getHeight() <= boxHeight) {
                    best = attempt;
                    low = size + 1;
                } else {
                    high = size - 1;
                }
            }
            if (dropCap) {
                // A big initial needs a first paragraph at least as tall as it is.
                int first = quote.text.indexOf('\n') < 0 ? quote.text.length() - 1 : quote.text.indexOf('\n');
                if (best == null || best.getLineForOffset(Math.max(0, first - 1)) < DROP_CAP_LINES) {
                    return null;
                }
            } else if (best == null) {
                best = quoteLayout(Math.round(18 * scale * em), ink, boxWidth, hang, false);
            }
            return best;
        }

        @Override
        protected void onDraw(Canvas canvas) {
            boolean dark = option("dark");
            int background = dark ? Color.BLACK : Color.WHITE;
            int ink = dark ? Color.WHITE : Color.BLACK;
            if (flashing) {
                canvas.drawColor(ink);
                return;
            }
            canvas.drawColor(background);
            int width = getWidth(), height = getHeight();
            // Sizes are designed for 800x480 and scaled to this screen.
            float scale = Math.min(width / 800f, height / 480f);
            int margin = Math.round(36 * scale);
            int boxWidth = width - 2 * margin;

            if (quote == null) {
                TextPaint paint = paint(28 * scale * em, ink);
                StaticLayout loading = layout("Opening the books…", paint, boxWidth, Layout.Alignment.ALIGN_CENTER);
                canvas.save();
                canvas.translate(margin, (height - loading.getHeight()) / 2f);
                loading.draw(canvas);
                canvas.restore();
                return;
            }

            int bottom = height - margin;
            float smallSize = 21 * scale * em;
            TextPaint small = paint(smallSize, ink);
            int footerBlock = 0;
            float footerWidth = 0;
            // Bottom-left corner: the weather, taking turns with any literary date for
            // today, which comes with a calendar and a caption ("Born on this day in 1943")
            // so the name is not taken for the author of the quote.
            boolean fresh = System.currentTimeMillis() - weatherAt < WEATHER_STALE_MS;
            String footer = fresh ? weather : null;
            String footerIcon = fresh ? weatherIcon : null;
            String caption = null;
            Calendar now = Calendar.getInstance();
            ArrayList<String> today = dates.get(String.format(Locale.US, "%02d-%02d",
                    now.get(Calendar.MONTH) + 1, now.get(Calendar.DAY_OF_MONTH)));
            int minute = now.get(Calendar.MINUTE);
            if (option("literary_dates") && today != null && !today.isEmpty()
                    && (footer == null || minute % 2 == 1)) {
                String line = today.get((minute / 2) % today.size());
                Matcher born = BORN.matcher(line);
                if (born.matches()) {
                    caption = "Born on this day in " + born.group(2);
                    footer = born.group(1);
                } else {
                    caption = "On this day";
                    footer = line;
                }
                footerIcon = "calendar";
            }
            if (footer != null) {
                float baseline = bottom - small.getFontMetrics().descent;
                float top = baseline + small.getFontMetrics().ascent;
                TextPaint captionPaint = paint(smallSize * 0.78f, ink);
                captionPaint.setTypeface(italic);
                float captionBaseline = 0;
                if (caption != null) {
                    captionBaseline = baseline - Math.round(smallSize * 1.12f);
                    top = captionBaseline + captionPaint.getFontMetrics().ascent;
                }
                float x = margin;
                if (footerIcon != null) {
                    float iconHeight, iconTop;
                    if (footerIcon.equals("calendar")) {
                        iconHeight = bottom - top;
                        iconTop = top;
                    } else {
                        iconHeight = Math.round(smallSize * 1.5f);
                        Rect cap = new Rect();
                        small.getTextBounds("H", 0, 1, cap);
                        iconTop = Math.min(baseline - cap.height() / 2f - iconHeight / 2f, bottom - iconHeight);
                    }
                    x += drawIcon(canvas, footerIcon, x, iconTop, iconHeight, ink, background, now)
                            + Math.round(smallSize * 0.45f);
                    top = Math.min(top, iconTop);
                }
                float room = boxWidth * 0.5f - (x - margin);
                CharSequence text = TextUtils.ellipsize(footer, small, room, TextUtils.TruncateAt.END);
                canvas.drawText(text, 0, text.length(), x, baseline, small);
                float used = small.measureText(text, 0, text.length());
                if (caption != null) {
                    CharSequence small2 = TextUtils.ellipsize(caption, captionPaint, room, TextUtils.TruncateAt.END);
                    canvas.drawText(small2, 0, small2.length(), x, captionBaseline, captionPaint);
                    used = Math.max(used, captionPaint.measureText(small2, 0, small2.length()));
                }
                footerWidth = x - margin + used;
                footerBlock = Math.round(bottom - top);
            }
            if (option("show_time") && shownMinute.length() == 5) {
                // The time in figures, small and grey, in the top-right margin.
                int hour = Integer.parseInt(shownMinute.substring(0, 2));
                String time = flag("clock_24h") || DateFormat.is24HourFormat(getContext()) ? shownMinute
                        : ((hour + 11) % 12 + 1) + shownMinute.substring(2);
                TextPaint timePaint = paint(smallSize * 0.85f, dark ? 0xFF999999 : 0xFF666666);
                timePaint.setTextAlign(Paint.Align.RIGHT);
                Rect digit = new Rect();
                timePaint.getTextBounds("8", 0, 1, digit);
                canvas.drawText(time, width - margin, Math.round((margin + digit.height()) / 2f), timePaint);
            }
            boolean credited = quote.title.length() > 0 || quote.author.length() > 0;
            if (credited) {
                SpannableStringBuilder credit = new SpannableStringBuilder("— ");
                int start = credit.length();
                credit.append(quote.title);
                credit.setSpan(new FontSpan(italic), start, credit.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
                if (quote.title.length() > 0 && quote.author.length() > 0) {
                    credit.append(", ");
                }
                credit.append(quote.author);
                // Leave the weather its corner, but never squeeze the credit below half width.
                int creditWidth = (int) Math.min(boxWidth * 0.9f,
                        Math.max(boxWidth * 0.5f, boxWidth - footerWidth - 24 * scale));
                StaticLayout block = layout(credit, small, creditWidth, Layout.Alignment.ALIGN_OPPOSITE);
                canvas.save();
                canvas.translate(margin + boxWidth - creditWidth, bottom - block.getHeight());
                block.draw(canvas);
                canvas.restore();
                footerBlock = Math.max(footerBlock, block.getHeight());
            }
            if (footerBlock > 0) {
                int gap = Math.round(smallSize * 0.9f);
                if (credited && option("ornament")) {
                    // A short rule with a diamond, like the one closing a chapter.
                    gap = Math.round(smallSize * 1.5f);
                    float y = bottom - footerBlock - gap / 2f, centre = width / 2f;
                    float half = 34 * scale, radius = Math.max(2f, 3 * scale), space = 4 * scale;
                    Paint rule = new Paint(Paint.ANTI_ALIAS_FLAG);
                    rule.setColor(ink);
                    rule.setStrokeWidth(Math.max(1f, scale));
                    canvas.drawLine(centre - half, y, centre - radius - space, y, rule);
                    canvas.drawLine(centre + radius + space, y, centre + half, y, rule);
                    Path diamond = new Path();
                    diamond.moveTo(centre, y - radius);
                    diamond.lineTo(centre + radius, y);
                    diamond.lineTo(centre, y + radius);
                    diamond.lineTo(centre - radius, y);
                    diamond.close();
                    canvas.drawPath(diamond, rule);
                }
                bottom -= footerBlock + gap;
            }

            int boxHeight = bottom - margin;
            int left = margin;
            float room = margin; // space to the left of the text that a hanging mark may use
            if (cover != null) {
                float coverHeight = Math.min(240 * scale, boxHeight);
                float coverWidth = coverHeight * cover.getWidth() / cover.getHeight();
                float limit = boxWidth * 0.3f;
                if (coverWidth > limit) {
                    coverHeight *= limit / coverWidth;
                    coverWidth = limit;
                }
                int top = margin + Math.round((boxHeight - coverHeight) / 2f);
                Rect where = new Rect(margin, top, margin + Math.round(coverWidth), top + Math.round(coverHeight));
                canvas.drawBitmap(cover, null, where, bitmapPaint);
                Paint frame = new Paint();
                frame.setStyle(Paint.Style.STROKE);
                frame.setStrokeWidth(Math.max(1f, scale));
                frame.setColor(dark ? Color.DKGRAY : Color.BLACK);
                canvas.drawRect(where, frame);
                int used = where.width() + Math.round(28 * scale);
                left += used;
                boxWidth -= used;
                room = 28 * scale;
            }

            int hang = 0;
            if (option("hanging_quotes")) {
                for (String paragraph : quote.text.split("\n")) {
                    if (paragraph.length() > 0 && OPENING_MARKS.indexOf(paragraph.charAt(0)) >= 0) {
                        hang = Math.round(room * 0.6f);
                    }
                }
            }
            String text = quote.text;
            boolean dropCap = option("drop_cap") && text.length() > 1
                    && Character.isUpperCase(text.charAt(0))
                    && indexOfIgnoreCase(text, quote.timeText) != 0;
            StaticLayout best = dropCap ? fit(ink, scale, boxWidth, boxHeight, hang, true) : null;
            if (best == null) {
                best = fit(ink, scale, boxWidth, boxHeight, hang, false);
            }
            canvas.save();
            canvas.translate(left - hang, margin + Math.max(0, (boxHeight - best.getHeight()) / 2f));
            best.draw(canvas);
            canvas.restore();
        }
    }

    private static int indexOfIgnoreCase(String text, String part) {
        if (part.length() == 0) {
            return -1;
        }
        for (int i = 0; i + part.length() <= text.length(); i++) {
            if (text.regionMatches(true, i, part, 0, part.length())) {
                return i;
            }
        }
        return -1;
    }
}
