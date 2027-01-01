// Copyright (C) MMVIII - MMXXVII Execute Software. All rights reserved.
// SPDX-License-Identifier: MIT

package org.anomalous.fission.demo;

import android.app.Activity;
import android.graphics.Canvas;
import android.graphics.Insets;
import android.graphics.Paint;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.content.res.ColorStateList;

/** A visible input check with no permissions, files, services or network. */
public final class MainActivity extends Activity {
    private static final int INK = 0xff14171b;
    private static final int PAPER = 0xfffff5e7;
    private static final int ORANGE = 0xffff884a;
    private static final int MUTED = 0xffb7babf;
    private static final int MINT = 0xff8ce3c9;
    private int taps;

    private int dp(int n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }

    private TextView line(String text, int size, int color, String font) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextColor(color);
        label.setTextSize(size);
        label.setTypeface(Typeface.create(font, Typeface.NORMAL));
        label.setGravity(Gravity.CENTER);
        return label;
    }

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (saved != null) taps = saved.getInt("taps");
        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setBackgroundColor(INK);
        page.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            view.setPadding(bars.left + dp(24), bars.top + dp(24), bars.right + dp(24), bars.bottom + dp(24));
            return insets;
        });
        TextView brand = line("FISSION    /    ANDROID", 12, ORANGE, "monospace");
        brand.setLetterSpacing(0.13f);
        page.addView(brand);
        TextView heading = line("Touch test", 34, PAPER, "sans-serif-medium");
        heading.setPadding(0, dp(12), 0, 0);
        page.addView(heading);

        View dial = new View(this) {
            private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);

            @Override protected void onDraw(Canvas canvas) {
                float radius = Math.min(getWidth(), getHeight()) * 0.41f;
                if (radius < 1) return;
                canvas.translate(getWidth() / 2f, getHeight() / 2f);
                paint.setStrokeCap(Paint.Cap.ROUND);
                paint.setStrokeWidth(radius * 0.045f);
                for (int tick = 0; tick < 36; tick++) {
                    paint.setColor(tick == taps % 36 ? MINT : tick < taps % 36 ? ORANGE : 0xff42474d);
                    float length = tick == taps % 36 ? 0.78f : 0.89f;
                    canvas.drawLine(0, -radius * length, 0, -radius, paint);
                    canvas.rotate(10);
                }
                String count = taps < 10 ? "0" + taps : Integer.toString(taps);
                paint.setTextAlign(Paint.Align.CENTER);
                paint.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
                paint.setTextSize(Math.min(radius * 0.82f, radius * 2.1f / count.length()));
                paint.setColor(PAPER);
                canvas.drawText(count, 0, -(paint.ascent() + paint.descent()) / 2, paint);
            }
        };
        page.addView(dial, new LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1));

        TextView status = line("", 16, MUTED, "sans-serif");
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        status.setPadding(0, 0, 0, dp(20));
        page.addView(status);
        Button button = new Button(this);
        button.setText("Send pulse");
        button.setAllCaps(false);
        button.setTextColor(INK);
        button.setTextSize(19);
        GradientDrawable face = new GradientDrawable();
        face.setColor(ORANGE);
        face.setCornerRadius(dp(16));
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(0x70ffffff), face, null));
        page.addView(button, LinearLayout.LayoutParams.MATCH_PARENT, dp(60));
        Runnable show = () -> {
            status.setTextColor(taps == 0 ? MUTED : MINT);
            status.setText(taps == 0 ? "Tap below to check input" : "Pulse " + taps + " received");
            dial.invalidate();
        };
        button.setOnClickListener(view -> {
            taps++;
            show.run();
        });
        show.run();
        setContentView(page);
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        state.putInt("taps", taps);
        super.onSaveInstanceState(state);
    }
}
