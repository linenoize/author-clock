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
import android.graphics.Rect;
import android.graphics.Typeface;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.text.Layout;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.StaticLayout;
import android.text.TextPaint;
import android.text.style.MetricAffectingSpan;
import android.util.Log;
import android.view.View;
import android.view.WindowManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.HashMap;
import java.util.Locale;
import java.util.Properties;
import java.util.Random;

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
    private static final String[] OPTION_KEYS = {"dark", "flash", "portrait"};
    private static final String[] OPTION_LABELS = {
        "White text on black (LCD screens)",
        "Flash the screen each hour (e-ink)",
        "Portrait",
    };

    /** One row of quotes.tsv. */
    private static final class Quote {
        String timeText = "", text = "", title = "", author = "", cover = "";
    }

    private final HashMap<String, ArrayList<Quote>> quotes = new HashMap<String, ArrayList<Quote>>();
    private final Random random = new Random();
    private final Handler handler = new Handler();
    private Properties settings = new Properties();
    private SharedPreferences prefs;
    private ClockView view;
    private Typeface regular, bold, italic;

    private volatile boolean quotesLoaded;
    private String shownMinute = "";
    private Quote quote;
    private Bitmap cover;
    private boolean flashing;

    private volatile String weather;
    private volatile long weatherAt;
    private volatile long weatherTriedAt;
    private volatile boolean weatherBusy;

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
        regular = Typeface.createFromAsset(getAssets(), "fonts/LibreBaskerville-Regular.ttf");
        bold = Typeface.createFromAsset(getAssets(), "fonts/LibreBaskerville-Bold.ttf");
        italic = Typeface.createFromAsset(getAssets(), "fonts/LibreBaskerville-Italic.ttf");
        applyOrientation();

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

    private boolean option(String key) {
        return prefs.getBoolean(key, "true".equals(settings.getProperty(key, "false")));
    }

    private void applyOrientation() {
        setRequestedOrientation(option("portrait")
                ? ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
                : ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE);
    }

    private void showOptions() {
        final boolean[] values = new boolean[OPTION_KEYS.length];
        for (int i = 0; i < values.length; i++) {
            values[i] = option(OPTION_KEYS[i]);
        }
        new AlertDialog.Builder(this)
                .setTitle("Author Clock")
                .setMultiChoiceItems(OPTION_LABELS, values, new DialogInterface.OnMultiChoiceClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which, boolean checked) {
                        values[which] = checked;
                    }
                })
                .setPositiveButton("OK", new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        SharedPreferences.Editor editor = prefs.edit();
                        for (int i = 0; i < values.length; i++) {
                            editor.putBoolean(OPTION_KEYS[i], values[i]);
                        }
                        editor.commit();
                        applyOrientation();
                        view.invalidate();
                    }
                })
                .setNegativeButton("Cancel", null)
                .show();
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
        int hour = now.get(Calendar.HOUR_OF_DAY), minute = now.get(Calendar.MINUTE);
        String key = String.format(Locale.US, "%02d:%02d", hour, minute);
        refreshWeather();
        if (key.equals(shownMinute)) {
            view.invalidate();
            return;
        }
        boolean first = shownMinute.length() == 0;
        shownMinute = key;
        ArrayList<Quote> list = quotes.get(key);
        quote = list == null ? fallback(hour, minute) : list.get(random.nextInt(list.size()));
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
        if (option("flash") && minute == 0 && !first) {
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
        final String latitude = settings.getProperty("latitude", "");
        final String longitude = settings.getProperty("longitude", "");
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
                            + "&current=temperature_2m,weather_code"
                            + "&daily=temperature_2m_max,temperature_2m_min"
                            + "&temperature_unit=" + settings.getProperty("units", "fahrenheit")
                            + "&timezone=auto&forecast_days=1";
                    weather = summarise(new JSONObject(fetch(url)));
                    weatherAt = System.currentTimeMillis();
                    view.postInvalidate();
                } catch (Exception e) {
                    Log.w(TAG, "weather failed: " + e);
                } finally {
                    weatherBusy = false;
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

    private static String describe(int code) {
        switch (code) {
            case 0: return "Clear";
            case 1: return "Mostly clear";
            case 2: return "Partly cloudy";
            case 3: return "Overcast";
            case 45: return "Fog";
            case 48: return "Freezing fog";
            case 51: return "Light drizzle";
            case 53: return "Drizzle";
            case 55: return "Heavy drizzle";
            case 56: case 57: return "Freezing drizzle";
            case 61: return "Light rain";
            case 63: return "Rain";
            case 65: return "Heavy rain";
            case 66: case 67: return "Freezing rain";
            case 71: return "Light snow";
            case 73: return "Snow";
            case 75: return "Heavy snow";
            case 77: return "Snow grains";
            case 80: return "Light showers";
            case 81: return "Showers";
            case 82: return "Heavy showers";
            case 85: return "Snow showers";
            case 86: return "Heavy snow showers";
            case 95: return "Thunderstorm";
            case 96: case 99: return "Thunderstorm, hail";
            default: return null;
        }
    }

    private static String summarise(JSONObject data) throws Exception {
        JSONObject current = data.getJSONObject("current");
        String text = Math.round(current.getDouble("temperature_2m")) + "°";
        String description = describe(current.optInt("weather_code", -1));
        if (description != null) {
            text += " " + description;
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
        return text;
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
                TextPaint paint = paint(28 * scale, ink);
                StaticLayout loading = layout("Opening the books…", paint, boxWidth, Layout.Alignment.ALIGN_CENTER);
                canvas.save();
                canvas.translate(margin, (height - loading.getHeight()) / 2f);
                loading.draw(canvas);
                canvas.restore();
                return;
            }

            int bottom = height - margin;
            TextPaint small = paint(21 * scale, ink);
            int footerBlock = 0;
            float footerWidth = 0;
            String footer = System.currentTimeMillis() - weatherAt < WEATHER_STALE_MS ? weather : null;
            if (footer != null) {
                footerWidth = small.measureText(footer);
                StaticLayout line = layout(footer, small, boxWidth, Layout.Alignment.ALIGN_NORMAL);
                footerBlock = line.getHeight();
                canvas.save();
                canvas.translate(margin, bottom - footerBlock);
                line.draw(canvas);
                canvas.restore();
            }
            if (quote.title.length() > 0 || quote.author.length() > 0) {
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
                bottom -= footerBlock + Math.round(21 * scale * 0.9f);
            }

            int boxHeight = bottom - margin;
            int left = margin;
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
            }

            SpannableStringBuilder text = new SpannableStringBuilder(quote.text);
            int at = indexOfIgnoreCase(quote.text, quote.timeText);
            if (at >= 0) {
                text.setSpan(new FontSpan(bold), at, at + quote.timeText.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            }
            // Largest font size whose wrapped text fits the box.
            int low = Math.round(18 * scale), high = Math.round(64 * scale);
            StaticLayout best = layout(text, paint(low, ink), boxWidth, Layout.Alignment.ALIGN_NORMAL);
            while (low <= high) {
                int size = (low + high) / 2;
                StaticLayout attempt = layout(text, paint(size, ink), boxWidth, Layout.Alignment.ALIGN_NORMAL);
                if (attempt.getHeight() <= boxHeight) {
                    best = attempt;
                    low = size + 1;
                } else {
                    high = size - 1;
                }
            }
            canvas.save();
            canvas.translate(left, margin + Math.max(0, (boxHeight - best.getHeight()) / 2f));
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
