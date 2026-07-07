package com.rdkcare.lan;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.PopupMenu;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import java.util.Locale;

public final class MainActivity extends Activity {
    private static final String PREFS = "rdk_care_lan";
    private static final String PREF_URL = "gateway_url";
    private static final String DEFAULT_URL = "http://10.45.24.166:4180";

    private WebView webView;
    private TextView connectionText;
    private View connectionDot;
    private ProgressBar progressBar;
    private String gatewayUrl;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        gatewayUrl = getSharedPreferences(PREFS, MODE_PRIVATE).getString(PREF_URL, DEFAULT_URL);
        buildInterface();
        configureWebView();
        loadGateway();
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void buildInterface() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.rgb(246, 248, 245));
        applyFullscreenInsets(root);

        LinearLayout toolbar = new LinearLayout(this);
        toolbar.setOrientation(LinearLayout.HORIZONTAL);
        toolbar.setGravity(Gravity.CENTER_VERTICAL);
        toolbar.setPadding(dp(16), 0, dp(8), 0);
        toolbar.setBackgroundColor(Color.rgb(248, 252, 249));
        root.addView(toolbar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                dp(40)
        ));

        connectionDot = new View(this);
        connectionDot.setBackground(circleDrawable(Color.rgb(211, 147, 84)));
        LinearLayout.LayoutParams dotParams = new LinearLayout.LayoutParams(dp(7), dp(7));
        dotParams.setMarginEnd(dp(8));
        toolbar.addView(connectionDot, dotParams);

        connectionText = new TextView(this);
        connectionText.setText("正在连接 RDK…");
        connectionText.setTextColor(Color.rgb(111, 128, 120));
        connectionText.setTextSize(11);
        connectionText.setSingleLine(true);
        connectionText.setGravity(Gravity.CENTER_VERTICAL);
        toolbar.addView(connectionText, new LinearLayout.LayoutParams(
                0,
                ViewGroup.LayoutParams.MATCH_PARENT,
                1f
        ));

        TextView more = toolbarAction("⋮", "更多操作");
        more.setOnClickListener(this::showToolbarMenu);
        toolbar.addView(more);

        progressBar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progressBar.setIndeterminate(true);
        progressBar.setVisibility(View.GONE);
        root.addView(progressBar, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                dp(3)
        ));

        webView = new WebView(this);
        root.addView(webView, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                0,
                1f
        ));
        setContentView(root);
    }

    private void applyFullscreenInsets(View root) {
        getWindow().setStatusBarColor(Color.TRANSPARENT);
        getWindow().setNavigationBarColor(Color.TRANSPARENT);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            getWindow().setNavigationBarContrastEnforced(false);
        }
        int lightSystemBars = View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            lightSystemBars |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        }
        getWindow().getDecorView().setSystemUiVisibility(lightSystemBars);

        root.setOnApplyWindowInsetsListener((view, insets) -> {
            int left;
            int top;
            int right;
            int bottom;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                android.graphics.Insets safe = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()
                );
                left = safe.left;
                top = safe.top;
                right = safe.right;
                bottom = safe.bottom;
            } else {
                left = insets.getSystemWindowInsetLeft();
                top = insets.getSystemWindowInsetTop();
                right = insets.getSystemWindowInsetRight();
                bottom = insets.getSystemWindowInsetBottom();
            }
            view.setPadding(left, top, right, bottom);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                return WindowInsets.CONSUMED;
            }
            return insets.consumeSystemWindowInsets();
        });
        root.post(root::requestApplyInsets);
    }

    private TextView toolbarAction(String text, String description) {
        TextView button = new TextView(this);
        button.setText(text);
        button.setContentDescription(description);
        button.setGravity(Gravity.CENTER);
        button.setTextSize(24);
        button.setTextColor(Color.rgb(51, 88, 72));
        GradientDrawable background = new GradientDrawable();
        background.setColor(Color.rgb(241, 247, 243));
        background.setCornerRadius(dp(12));
        background.setStroke(dp(1), Color.rgb(225, 233, 228));
        button.setBackground(background);
        button.setClickable(true);
        button.setFocusable(true);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                dp(34),
                dp(34)
        );
        params.setMarginStart(dp(8));
        button.setLayoutParams(params);
        return button;
    }

    private GradientDrawable circleDrawable(int color) {
        GradientDrawable drawable = new GradientDrawable();
        drawable.setShape(GradientDrawable.OVAL);
        drawable.setColor(color);
        return drawable;
    }

    private void showToolbarMenu(View anchor) {
        PopupMenu menu = new PopupMenu(this, anchor);
        menu.getMenu().add("刷新页面");
        menu.getMenu().add("连接设置");
        menu.setOnMenuItemClickListener(item -> {
            if ("刷新页面".contentEquals(item.getTitle())) {
                loadGateway();
            } else {
                showGatewaySettings();
            }
            return true;
        });
        menu.show();
    }

    private void configureWebView() {
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(false);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);
        settings.setMediaPlaybackRequiresUserGesture(true);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setUserAgentString(settings.getUserAgentString() + " RDKCareLAN/0.1");
        CookieManager.getInstance().setAcceptCookie(false);

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                progressBar.setVisibility(View.VISIBLE);
                setConnectionState("正在连接 " + hostLabel(url), false);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                progressBar.setVisibility(View.GONE);
                setConnectionState("已连接 · " + hostLabel(url), true);
            }

            @Override
            public void onReceivedError(
                    WebView view,
                    WebResourceRequest request,
                    WebResourceError error
            ) {
                if (request.isForMainFrame()) {
                    progressBar.setVisibility(View.GONE);
                    setConnectionState("连接失败，请检查 Wi‑Fi 和 RDK 地址", false);
                    Toast.makeText(
                            MainActivity.this,
                            "无法连接 RDK：" + error.getDescription(),
                            Toast.LENGTH_LONG
                    ).show();
                }
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String candidate = request.getUrl().toString();
                if (isAllowedLanUrl(candidate)) {
                    return false;
                }
                Toast.makeText(
                        MainActivity.this,
                        "为保护隐私，App 只允许访问局域网地址",
                        Toast.LENGTH_SHORT
                ).show();
                return true;
            }
        });
    }

    private void setConnectionState(String text, boolean connected) {
        connectionText.setText(text);
        connectionText.setTextColor(connected
                ? Color.rgb(50, 133, 91)
                : Color.rgb(174, 91, 67));
        connectionDot.setBackground(circleDrawable(connected
                ? Color.rgb(73, 190, 137)
                : Color.rgb(211, 147, 84)));
    }

    private String hostLabel(String url) {
        Uri uri = Uri.parse(url);
        String host = uri.getHost();
        int port = uri.getPort();
        return host == null ? "RDK" : host + (port > 0 ? ":" + port : "");
    }

    private void loadGateway() {
        String normalized = normalizeUrl(gatewayUrl);
        if (!isAllowedLanUrl(normalized)) {
            setConnectionState("地址无效，请重新设置", false);
            showGatewaySettings();
            return;
        }
        gatewayUrl = normalized;
        webView.loadUrl(gatewayUrl);
    }

    private void showGatewaySettings() {
        EditText input = new EditText(this);
        input.setSingleLine(true);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        input.setText(gatewayUrl);
        input.setSelection(input.getText().length());
        int padding = dp(20);
        LinearLayout container = new LinearLayout(this);
        container.setPadding(padding, dp(4), padding, 0);
        container.addView(input, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        ));

        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle("RDK 局域网地址")
                .setMessage("手机和 RDK 必须连接同一网络。例如：http://10.45.24.166:4180")
                .setView(container)
                .setNegativeButton("取消", null)
                .setPositiveButton("保存并连接", null)
                .create();
        dialog.setOnShowListener(ignored -> dialog.getButton(AlertDialog.BUTTON_POSITIVE)
                .setOnClickListener(view -> {
                    String candidate = normalizeUrl(input.getText().toString().trim());
                    if (!isAllowedLanUrl(candidate)) {
                        input.setError("请输入局域网 HTTP/HTTPS 地址");
                        return;
                    }
                    gatewayUrl = candidate;
                    getSharedPreferences(PREFS, MODE_PRIVATE)
                            .edit()
                            .putString(PREF_URL, gatewayUrl)
                            .apply();
                    dialog.dismiss();
                    loadGateway();
                }));
        dialog.show();
    }

    private String normalizeUrl(String value) {
        String trimmed = value == null ? "" : value.trim();
        if (!trimmed.contains("://")) {
            trimmed = "http://" + trimmed;
        }
        while (trimmed.endsWith("/")) {
            trimmed = trimmed.substring(0, trimmed.length() - 1);
        }
        return trimmed;
    }

    private boolean isAllowedLanUrl(String value) {
        try {
            Uri uri = Uri.parse(value);
            String scheme = uri.getScheme();
            String host = uri.getHost();
            if (scheme == null || host == null) return false;
            if (!scheme.equalsIgnoreCase("http") && !scheme.equalsIgnoreCase("https")) return false;
            return isPrivateHost(host.toLowerCase(Locale.ROOT));
        } catch (RuntimeException ignored) {
            return false;
        }
    }

    private boolean isPrivateHost(String host) {
        if (host.equals("localhost") || host.endsWith(".local")) return true;
        String[] parts = host.split("\\.");
        if (parts.length != 4) return false;
        try {
            int a = Integer.parseInt(parts[0]);
            int b = Integer.parseInt(parts[1]);
            for (String part : parts) {
                int value = Integer.parseInt(part);
                if (value < 0 || value > 255) return false;
            }
            return a == 10
                    || a == 127
                    || (a == 192 && b == 168)
                    || (a == 172 && b >= 16 && b <= 31);
        } catch (NumberFormatException ignored) {
            return false;
        }
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onPause() {
        if (webView != null) webView.onPause();
        super.onPause();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) webView.onResume();
    }

    @Override
    protected void onDestroy() {
        if (webView != null) {
            webView.stopLoading();
            webView.destroy();
        }
        super.onDestroy();
    }
}
