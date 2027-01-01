package com.xiaoya.zterouter;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.text.InputType;
import android.graphics.drawable.GradientDrawable;
import android.util.Base64;
import android.view.Gravity;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JsPromptResult;
import android.webkit.JsResult;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import java.net.URI;

/**
 * ZTEPlus 原生壳：只跑 http://192.168.5.1:9099/ 的完整 SPA（流量/设备/插件/广告拦截/
 * AI/事件/诊断/系统/更新/Mesh/远程等全部功能）。
 * 已彻底移除路由器原厂后台（192.168.5.1:80）的加密登录、内置面板与所有原生桥。
 */
public class MainActivity extends Activity {

    private static final int REQ_FILE = 1001;
    private static final String BASE = "http://192.168.5.1:9099";

    private WebView web;
    private LinearLayout top;
    private View divider;
    private ProgressBar prog;
    private TextView titleView, subView;
    private final java.util.List<GradientDrawable> chips = new java.util.ArrayList<GradientDrawable>();
    private final java.util.List<ImageButton> iconBtns = new java.util.ArrayList<ImageButton>();
    private ZtePlusClient plus;
    private SharedPreferences prefs;
    private ValueCallback<Uri[]> filePathCallback;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("zteplus", MODE_PRIVATE);
        plus = new ZtePlusClient(unpack(prefs.getString("pwd", "")));

        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setBackgroundColor(0xFFF4F6FA);

        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.VERTICAL);

        top = new LinearLayout(this);
        top.setOrientation(LinearLayout.HORIZONTAL);
        top.setGravity(Gravity.CENTER_VERTICAL);
        top.setPadding(dp(10), 0, dp(8), 0);
        header.addView(top, new LinearLayout.LayoutParams(-1, dp(52)));

        divider = new View(this);
        header.addView(divider, new LinearLayout.LayoutParams(-1, dp(1)));

        prog = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        prog.setMax(100);
        prog.setProgress(0);
        prog.setVisibility(View.GONE);
        header.addView(prog, new LinearLayout.LayoutParams(-1, dp(2)));
        column.addView(header, new LinearLayout.LayoutParams(-1, -2));

        // 绿色圆角品牌徽章，呼应 9099 登录页的绿色 Home 图标
        GradientDrawable badgeBg = new GradientDrawable();
        badgeBg.setShape(GradientDrawable.RECTANGLE);
        badgeBg.setCornerRadius(dp(9));
        badgeBg.setColor(0xFF10B981);
        FrameLayout badge = new FrameLayout(this);
        badge.setBackground(badgeBg);
        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.ic_brand);
        badge.addView(logo, new FrameLayout.LayoutParams(dp(22), dp(22), Gravity.CENTER));
        top.addView(badge, new LinearLayout.LayoutParams(dp(32), dp(32)));

        LinearLayout txt = new LinearLayout(this);
        txt.setOrientation(LinearLayout.VERTICAL);
        txt.setPadding(dp(10), 0, 0, 0);
        titleView = new TextView(this);
        titleView.setText("ZTEPlus");
        titleView.setTextSize(14.5f);
        titleView.setTypeface(null, android.graphics.Typeface.BOLD);
        txt.addView(titleView, new LinearLayout.LayoutParams(-2, -2));
        subView = new TextView(this);
        subView.setText("192.168.5.1:9099");
        subView.setTextSize(10.5f);
        txt.addView(subView, new LinearLayout.LayoutParams(-2, -2));
        top.addView(txt, new LinearLayout.LayoutParams(0, -2, 1f));

        addIconBtn(R.drawable.ic_refresh, new View.OnClickListener() {
            public void onClick(View v) { load9099(); }
        });
        addIconBtn(R.drawable.ic_key, new View.OnClickListener() {
            public void onClick(View v) { askPwd(); }
        });
        addIconBtn(R.drawable.ic_open, new View.OnClickListener() {
            public void onClick(View v) { openExternal(BASE + "/"); }
        });

        web = new WebView(this);
        web.setBackgroundColor(0xFFF4F6FA);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(true);
        s.setLoadsImagesAutomatically(true);
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(false);
        s.setSupportZoom(false);
        s.setTextZoom(100);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        try {
            WebView.setWebContentsDebuggingEnabled(true);
        } catch (Throwable ignored) {
        }

        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        try {
            cm.setAcceptThirdPartyCookies(web, true);
        } catch (Throwable ignored) {
        }

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                Uri u = req == null ? null : req.getUrl();
                return u != null && handleOutside(u.toString());
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView v, String url) {
                return handleOutside(url);
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, android.webkit.WebResourceError err) {
                if (req != null && req.isForMainFrame() && req.getUrl() != null
                        && req.getUrl().toString().startsWith(BASE)) {
                    String detail = err == null ? "" : (" (" + err.getErrorCode() + ") " + err.getDescription());
                    showError("连接 9099 失败" + detail + "\n" + req.getUrl());
                }
            }

            @Override
            public void onReceivedError(WebView v, int code, String desc, String failingUrl) {
                // API<23 没有 isForMainFrame，只在主文档地址匹配时提示，避免子资源 404 顶掉整页
                if (Build.VERSION.SDK_INT < 23 && (BASE + "/").equals(failingUrl)) {
                    showError("连接 9099 失败 (" + code + ") " + desc + "\n" + failingUrl);
                }
            }

            @Override
            public void onReceivedHttpError(WebView v, WebResourceRequest req, WebResourceResponse resp) {
                if (req != null && req.isForMainFrame() && resp != null) {
                    showError("HTTP " + resp.getStatusCode() + " " + req.getUrl());
                }
            }

            @Override
            public void onPageFinished(final WebView v, String url) {
                if (url == null || !url.startsWith(BASE)) return;
                v.postDelayed(new Runnable() {
                    public void run() {
                        v.evaluateJavascript(
                                "(function(){return (document.body&&document.body.innerText||'').trim().length<2?'blank':'ok';})()",
                                new ValueCallback<String>() {
                                    public void onReceiveValue(String val) {
                                        if ("\"blank\"".equals(val)) {
                                            showError("9099 页面脚本未执行（本机 WebView 版本过旧或静态资源加载失败）");
                                        }
                                    }
                                });
                    }
                }, 1800);
            }
        });

        web.setWebChromeClient(new Chrome());
        web.setDownloadListener(new DownloadListener() {
            public void onDownloadStart(String url, String ua, String cd, String mime, long len) {
                startDownload(url, cd);
            }
        });

        column.addView(web, new LinearLayout.LayoutParams(-1, 0, 1f));
        setContentView(column);
        styleTop();

        load9099();
    }

    /** 顶栏跟随 9099 的浅色卡片 + 品牌绿设计语言，深色模式自动切深灰 */
    private void styleTop() {
        boolean dark = isNight();
        int bg = dark ? 0xFF171D26 : 0xFFFFFF;
        int line = dark ? 0xFF28323F : 0xFFE8ECF1;
        int tint = dark ? 0xFFD6DEE8 : 0xFF4B5563;
        int chip = dark ? 0xFF26303D : 0xFFF1F4F8;
        int title = dark ? 0xFFF3F6FA : 0xFF111827;
        int sub = dark ? 0xFF8C99AA : 0xFF8A94A6;
        top.setBackgroundColor(bg);
        divider.setBackgroundColor(line);
        titleView.setTextColor(title);
        subView.setTextColor(sub);
        for (int i = 0; i < chips.size(); i++) {
            chips.get(i).setColor(chip);
            iconBtns.get(i).getDrawable().mutate().setColorFilter(tint, android.graphics.PorterDuff.Mode.SRC_IN);
        }
        prog.getProgressDrawable().setColorFilter(0xFF10B981, android.graphics.PorterDuff.Mode.SRC_IN);
        if (web != null) web.setBackgroundColor(dark ? 0xFF0C1219 : 0xFFF4F6FA);
        if (Build.VERSION.SDK_INT >= 23) {
            getWindow().setStatusBarColor(bg);
            getWindow().getDecorView().setSystemUiVisibility(
                    dark ? 0 : View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR);
        }
    }

    private boolean isNight() {
        int mode = getResources().getConfiguration().uiMode & android.content.res.Configuration.UI_MODE_NIGHT_MASK;
        return mode == android.content.res.Configuration.UI_MODE_NIGHT_YES;
    }

    @Override
    public void onConfigurationChanged(android.content.res.Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        styleTop();
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density + 0.5f);
    }

    private void addIconBtn(int icon, View.OnClickListener click) {
        ImageButton b = new ImageButton(this);
        b.setImageResource(icon);
        b.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
        b.setPadding(dp(8), dp(8), dp(8), dp(8));
        GradientDrawable chip = new GradientDrawable();
        chip.setShape(GradientDrawable.OVAL);
        chip.setColor(isNight() ? 0xFF26303D : 0xFFF1F4F8);
        chips.add(chip);
        b.setBackground(new android.graphics.drawable.RippleDrawable(
                android.content.res.ColorStateList.valueOf(isNight() ? 0x33FFFFFF : 0x1A1F2937),
                chip, null));
        b.setOnClickListener(click);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(dp(34), dp(34));
        lp.leftMargin = iconBtns.isEmpty() ? dp(4) : dp(6);
        iconBtns.add(b);
        top.addView(b, lp);
    }

    /** 保存的 9099 密码先登录拿会话 Cookie 注入 WebView；没密码就直接显示 9099 登录页 */
    private void load9099() {
        web.stopLoading();
        new Thread(new Runnable() {
            public void run() {
                final String ck = plus.cookieForWebView();
                runOnUiThread(new Runnable() {
                    public void run() {
                        try {
                            CookieManager cm = CookieManager.getInstance();
                            cm.setAcceptCookie(true);
                            String base = BASE + "/";
                            String old = cm.getCookie(base);
                            if (old != null && !old.isEmpty()) {
                                for (String pair : old.split(";")) {
                                    String p = pair.trim();
                                    int eq = p.indexOf('=');
                                    if (eq > 0) cm.setCookie(base, p.substring(0, eq).trim() + "=; Max-Age=0");
                                }
                            }
                            if (ck != null && !ck.isEmpty()) {
                                for (String pair : ck.split(";")) {
                                    String p = pair.trim();
                                    int eq = p.indexOf('=');
                                    if (eq > 0) cm.setCookie(base, p.substring(0, eq).trim() + "=" + p.substring(eq + 1).trim());
                                }
                            }
                            cm.flush();
                        } catch (Throwable ignored) {
                        }
                        web.loadUrl(BASE + "/");
                    }
                });
            }
        }).start();
    }

    /** 原生弹窗设置 9099 面板密码；清空密码则回到 9099 自己的登录页 */
    private void askPwd() {
        final EditText et = new EditText(this);
        et.setHint("ZTEPlus（9099）面板密码");
        et.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        et.setText(plus.getPassword());
        et.setSelection(et.getText().length());
        new AlertDialog.Builder(this)
                .setTitle("设置 9099 面板密码")
                .setMessage("只用于 http://192.168.5.1:9099/ 的 ZTEPlus 面板，与路由器原厂密码、Wi-Fi 密码无关。留空可回到面板登录页手动输入。")
                .setView(et)
                .setPositiveButton("保存并进入", new DialogInterface.OnClickListener() {
                    public void onClick(DialogInterface d, int i) {
                        String p = et.getText().toString().trim();
                        plus.setPassword(p);
                        prefs.edit().putString("pwd", pack(p)).apply();
                        load9099();
                    }
                })
                .setNegativeButton("取消", null)
                .show();
    }

    /** 非 9099 的地址交给系统浏览器，不劫持面板内部跳转 */
    private boolean handleOutside(String url) {
        if (url == null) return false;
        try {
            URI u = new URI(url);
            String host = u.getHost();
            if ("192.168.5.1".equals(host) && u.getPort() == 9099) return false;
            String scheme = u.getScheme();
            if ("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)
                    || "tel".equalsIgnoreCase(scheme) || "mailto".equalsIgnoreCase(scheme)) {
                openExternal(url);
                return true;
            }
        } catch (Throwable ignored) {
        }
        return false;
    }

    private void openExternal(String url) {
        try {
            Intent it = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            it.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(it);
        } catch (Throwable t) {
            Toast.makeText(this, "没有可用的浏览器", Toast.LENGTH_SHORT).show();
        }
    }

    private void showError(String msg) {
        try {
            String safe = msg == null ? "" : msg.replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>");
            String html = "<!doctype html><meta charset='utf-8'>"
                    + "<body style='margin:0;padding:24px;background:#f4f6fa;color:#333;"
                    + "font:14px/1.7 sans-serif'>"
                    + "<div style='font-size:17px;font-weight:bold;color:#1573d8;margin-bottom:12px'>"
                    + "无法打开 ZTEPlus 面板</div><div>" + safe + "</div>"
                    + "<div style='margin-top:16px'><a href='" + BASE + "/' style='color:#1573d8'>点击重试</a>"
                    + " · 请确认手机已连上路由器 Wi-Fi，且浏览器能打开 http://192.168.5.1:9099/</div></body>";
            web.loadDataWithBaseURL(BASE + "/", html, "text/html", "UTF-8", null);
        } catch (Throwable ignored) {
        }
    }

    private void startDownload(String url, String contentDisposition) {
        try {
            String name = "zteplus-download";
            if (contentDisposition != null) {
                java.util.regex.Matcher m = java.util.regex.Pattern
                        .compile("filename\\*?=(?:UTF-8'')?\"?([^\";]+)\"?").matcher(contentDisposition);
                if (m.find()) name = m.group(1);
            }
            DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
            req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
            req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
            req.allowScanningByMediaScanner();
            ((DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE)).enqueue(req);
            Toast.makeText(this, "已开始下载：" + name, Toast.LENGTH_SHORT).show();
        } catch (Throwable t) {
            openExternal(url);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == REQ_FILE) {
            if (filePathCallback == null) return;
            Uri[] results = null;
            if (resultCode == RESULT_OK && data != null) {
                String path = data.getDataString();
                if (path != null) results = new Uri[]{Uri.parse(path)};
                if (data.getClipData() != null) {
                    int n = data.getClipData().getItemCount();
                    results = new Uri[n];
                    for (int i = 0; i < n; i++) results[i] = data.getClipData().getItemAt(i).getUri();
                }
            }
            filePathCallback.onReceiveValue(results);
            filePathCallback = null;
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) {
            web.goBack();
            return;
        }
        new AlertDialog.Builder(this)
                .setMessage("退出 ZTEPlus？")
                .setPositiveButton("退出", new DialogInterface.OnClickListener() {
                    public void onClick(DialogInterface d, int i) { finish(); }
                })
                .setNegativeButton("取消", null)
                .show();
    }

    @Override
    protected void onDestroy() {
        if (filePathCallback != null) {
            filePathCallback.onReceiveValue(null);
            filePathCallback = null;
        }
        if (web != null) {
            web.stopLoading();
            web.destroy();
        }
        super.onDestroy();
    }

    private static String pack(String s) {
        if (s == null || s.isEmpty()) return "";
        try {
            byte[] b = s.getBytes("UTF-8");
            for (int i = 0; i < b.length; i++) b[i] ^= (byte) (0x37 + (i * 7) % 251);
            return Base64.encodeToString(b, Base64.NO_WRAP);
        } catch (Exception e) {
            return "";
        }
    }

    private static String unpack(String s) {
        if (s == null || s.isEmpty()) return "";
        try {
            byte[] b = Base64.decode(s, Base64.NO_WRAP);
            for (int i = 0; i < b.length; i++) b[i] ^= (byte) (0x37 + (i * 7) % 251);
            return new String(b, "UTF-8");
        } catch (Exception e) {
            return "";
        }
    }

    private class Chrome extends WebChromeClient {

        @Override
        public void onProgressChanged(WebView v, int newProgress) {
            prog.setProgress(newProgress);
            prog.setVisibility(newProgress >= 100 ? View.GONE : View.VISIBLE);
        }

        @Override
        public boolean onJsAlert(WebView v, String url, String message, final JsResult r) {
            new AlertDialog.Builder(MainActivity.this)
                    .setMessage(message)
                    .setPositiveButton("知道了", new DialogInterface.OnClickListener() {
                        public void onClick(DialogInterface d, int i) { r.confirm(); }
                    })
                    .setOnCancelListener(new DialogInterface.OnCancelListener() {
                        public void onCancel(DialogInterface d) { r.cancel(); }
                    })
                    .show();
            return true;
        }

        @Override
        public boolean onJsConfirm(WebView v, String url, String message, final JsResult r) {
            new AlertDialog.Builder(MainActivity.this)
                    .setMessage(message)
                    .setPositiveButton("确定", new DialogInterface.OnClickListener() {
                        public void onClick(DialogInterface d, int i) { r.confirm(); }
                    })
                    .setNegativeButton("取消", new DialogInterface.OnClickListener() {
                        public void onClick(DialogInterface d, int i) { r.cancel(); }
                    })
                    .setOnCancelListener(new DialogInterface.OnCancelListener() {
                        public void onCancel(DialogInterface d) { r.cancel(); }
                    })
                    .show();
            return true;
        }

        @Override
        public boolean onJsPrompt(WebView v, String url, String message, String def,
                                  final JsPromptResult r) {
            final EditText et = new EditText(MainActivity.this);
            et.setInputType(InputType.TYPE_CLASS_TEXT);
            et.setText(def == null ? "" : def);
            et.setSelection(et.getText().length());
            new AlertDialog.Builder(MainActivity.this)
                    .setMessage(message)
                    .setView(et)
                    .setPositiveButton("确定", new DialogInterface.OnClickListener() {
                        public void onClick(DialogInterface d, int i) { r.confirm(et.getText().toString()); }
                    })
                    .setNegativeButton("取消", new DialogInterface.OnClickListener() {
                        public void onClick(DialogInterface d, int i) { r.cancel(); }
                    })
                    .setOnCancelListener(new DialogInterface.OnCancelListener() {
                        public void onCancel(DialogInterface d) { r.cancel(); }
                    })
                    .show();
            return true;
        }

        /** 9099 的系统备份恢复、插件安装、事件导入都要用到 <input type="file"> */
        @Override
        public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams params) {
            if (filePathCallback != null) filePathCallback.onReceiveValue(null);
            filePathCallback = cb;
            try {
                Intent it = new Intent(Intent.ACTION_GET_CONTENT);
                it.addCategory(Intent.CATEGORY_OPENABLE);
                String[] types = params == null ? null : params.getAcceptTypes();
                if (types != null && types.length > 0 && types[0] != null && !types[0].isEmpty()) {
                    java.util.ArrayList<String> list = new java.util.ArrayList<String>();
                    for (String t : types) {
                        if (t == null) continue;
                        t = t.trim();
                        if (!t.isEmpty()) list.add(t);
                    }
                    if (!list.isEmpty()) {
                        it.setType(list.size() == 1 ? list.get(0) : "*/*");
                        if (list.size() > 1) it.putExtra(Intent.EXTRA_MIME_TYPES, list.toArray(new String[0]));
                    } else {
                        it.setType("*/*");
                    }
                } else {
                    it.setType("*/*");
                }
                if (params != null && params.getMode() == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE) {
                    it.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                }
                startActivityForResult(Intent.createChooser(it, "选择文件"), REQ_FILE);
                return true;
            } catch (Throwable t) {
                filePathCallback.onReceiveValue(null);
                filePathCallback = null;
                return false;
            }
        }
    }
}
