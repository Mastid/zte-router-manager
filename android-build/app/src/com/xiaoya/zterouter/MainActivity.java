package com.xiaoya.zterouter;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.net.ConnectivityManager;
import android.net.NetworkInfo;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.text.InputType;
import android.util.Base64;
import android.util.DisplayMetrics;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.JsPromptResult;
import android.webkit.JsResult;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;

import org.json.JSONObject;

import java.net.Inet6Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.util.Collections;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 单页外壳：界面用内置 HTML（复用已在电脑上验证过的面板），
 * 网络与加密走 ZteClient（纯 Java，已在桌面 JVM 上验证过加解密）。
 */
public class MainActivity extends Activity {

    private WebView web;
    private WebView plusWeb;
    private LinearLayout plusTop, plusWrap;
    private FrameLayout root;
    private boolean plusShown = false;
    private ZteClient client;
    private ZtePlusClient plus;
    private SharedPreferences prefs;
    private long appStartMs;

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        appStartMs = SystemClock.elapsedRealtime();
        prefs = getSharedPreferences("router", MODE_PRIVATE);
        client = new ZteClient("192.168.5.1");
        // 双地址：家里 Wi-Fi 直连 + 外网隧道地址，启动时自动选通的那个
        client.setCandidates(
                prefs.getString("hostLocal", prefs.getString("host", "192.168.5.1")),
                prefs.getString("hostRemote", ""),
                prefs.getString("hostKind", "lan"));
        // 清理后台 / Activity 重建后把上次的会话与密码接回来，
        // 页面问 /api/state 时会自动校验并静默重登，不用用户再输密码。
        client.importSession(prefs.getString("session", ""));
        client.setSavedPwd(unpack(prefs.getString("pwd", "")));
        // 9099 系统资源密码内置，首次启动自动登录读取，无需手动配置
        String zp = unpack(prefs.getString("zteplus_pwd", ""));
        if (zp.isEmpty()) {
            zp = "1626168076xiaoqq";
            prefs.edit().putString("zteplus_pwd", pack(zp)).apply();
        }
        plus = new ZtePlusClient(zp);

        web = new WebView(this);
        web.setBackgroundColor(isNight() ? 0xFF0C1219 : 0xFFF4F6FA);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowFileAccess(true);
        try {
            // file:// 页面下脚本可能被当作不透明源，这两项可避免存储类 API 抛 SecurityError
            s.setAllowFileAccessFromFileURLs(true);
            s.setAllowUniversalAccessFromFileURLs(true);
        } catch (Throwable ignored) {
        }
        s.setLoadsImagesAutomatically(true);
        s.setSupportZoom(false);
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(false);
        s.setTextZoom(100);

        web.setWebViewClient(new WebViewClient());
        web.setWebChromeClient(new Chrome());
        web.addJavascriptInterface(new Bridge(), "Z");

        try {
            WebView.setWebContentsDebuggingEnabled(true);   // 方便 chrome://inspect 调试
        } catch (Throwable ignored) {
        }

        setContentView(buildRoot());
        web.loadUrl("file:///android_asset/index.html");
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density + 0.5f);
    }

    /**
     * 主面板WebView + 内嵌 ZTEPlus（192.168.5.1:9099）完整面板WebView。
     * 9099 是完整 SPA（流量/设备/插件/广告拦截/AI/诊断/系统更新等全部功能），
     * 直接原生内嵌，登录 Cookie 由 ZtePlusClient 注入，等于把 9099 整套功能搬进 App。
     */
    private View buildRoot() {
        root = new FrameLayout(this);
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));

        plusWrap = new LinearLayout(this);
        plusWrap.setOrientation(LinearLayout.VERTICAL);
        plusWrap.setVisibility(View.GONE);

        plusTop = new LinearLayout(this);
        plusTop.setOrientation(LinearLayout.HORIZONTAL);
        plusTop.setGravity(Gravity.CENTER_VERTICAL);
        plusTop.setBackgroundColor(0xFF1573D8);
        plusTop.setPadding(dp(6), 0, dp(6), 0);
        plusWrap.addView(plusTop, new LinearLayout.LayoutParams(-1, dp(48)));

        Button back = barBtn("‹ 返回");
        back.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { closePlusPage(); }
        });
        plusTop.addView(back);

        android.widget.TextView title = new android.widget.TextView(this);
        title.setText("ZTEPlus 完整面板");
        title.setTextColor(0xFFFFFFFF);
        title.setTextSize(15);
        title.setTypeface(null, android.graphics.Typeface.BOLD);
        title.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams tp = new LinearLayout.LayoutParams(0, -1, 1f);
        plusTop.addView(title, tp);

        Button refr = barBtn("刷新");
        refr.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { openPlusPage(); }
        });
        plusTop.addView(refr);

        Button pwdBtn = barBtn("密码");
        pwdBtn.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) { askPlusPwd(); }
        });
        plusTop.addView(pwdBtn);

        plusWeb = new WebView(this);
        plusWeb.setBackgroundColor(isNight() ? 0xFF0C1219 : 0xFFF4F6FA);
        WebSettings ps = plusWeb.getSettings();
        ps.setJavaScriptEnabled(true);
        ps.setDomStorageEnabled(true);
        ps.setDatabaseEnabled(true);
        ps.setAllowFileAccess(true);
        ps.setLoadsImagesAutomatically(true);
        ps.setUseWideViewPort(true);
        ps.setLoadWithOverviewMode(false);
        ps.setTextZoom(100);
        ps.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        try {
            CookieManager.getInstance().setAcceptThirdPartyCookies(plusWeb, true);
        } catch (Throwable ignored) {
        }
        plusWeb.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView v, int code, String desc, String failingUrl) {
                showPlusError("加载失败 (" + code + ") " + desc + "\n" + failingUrl);
            }

            @Override
            public void onReceivedHttpError(WebView v, android.webkit.WebResourceRequest req,
                                            android.webkit.WebResourceResponse resp) {
                if (req != null && req.isForMainFrame() && resp != null) {
                    showPlusError("HTTP " + resp.getStatusCode() + " " + req.getUrl());
                }
            }

            @Override
            public void onPageFinished(final WebView v, String url) {
                if (url == null || !url.startsWith(ZtePlusClient.baseUrl())) return;
                v.postDelayed(new Runnable() {
                    public void run() {
                        if (!plusShown) return;
                        v.evaluateJavascript(
                                "(function(){var t=(document.body&&document.body.innerText||'').trim();"
                                        + "return (t.length<2)?'blank':'ok';})()",
                                new ValueCallback<String>() {
                                    public void onReceiveValue(String val) {
                                        if ("\"blank\"".equals(val)) {
                                            showPlusError("9099 页面脚本未执行（本机 WebView 版本过旧或静态资源加载失败）");
                                        }
                                    }
                                });
                    }
                }, 1800);
            }
        });
        plusWeb.setWebChromeClient(new Chrome());
        plusWeb.setDownloadListener(new android.webkit.DownloadListener() {
            public void onDownloadStart(String url, String ua, String cd, String mime, long len) {
                try {
                    android.content.Intent it = new android.content.Intent(
                            android.content.Intent.ACTION_VIEW, android.net.Uri.parse(url));
                    it.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK);
                    MainActivity.this.startActivity(it);
                } catch (Throwable ignored) {
                }
            }
        });
        CookieManager.getInstance().setAcceptCookie(true);
        plusWrap.addView(plusWeb, new LinearLayout.LayoutParams(-1, 0, 1f));

        root.addView(plusWrap, new FrameLayout.LayoutParams(-1, -1));
        return root;
    }

    private Button barBtn(String text) {
        Button b = new Button(this);
        b.setText(text);
        b.setTextColor(0xFFFFFFFF);
        b.setTextSize(12.5f);
        b.setBackgroundColor(0x00000000);
        b.setPadding(dp(8), dp(6), dp(8), dp(6));
        b.setMinWidth(0);
        b.setMinimumWidth(0);
        return b;
    }

    /** 9099 页面加载失败时给出可读提示，避免静默白屏 */
    private void showPlusError(String msg) {
        try {
            String safe = msg == null ? "" : msg.replace("\\", "\\\\").replace("\"", "\\\"")
                    .replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>");
            String html = "<!doctype html><meta charset='utf-8'>"
                    + "<body style='margin:0;padding:24px;background:#f4f6fa;color:#333;"
                    + "font:14px/1.7 sans-serif'>"
                    + "<div style='font-size:17px;font-weight:bold;color:#1573d8;margin-bottom:12px'>"
                    + "ZTEPlus 面板加载失败</div>"
                    + "<div>" + safe + "</div>"
                    + "<div style='margin-top:14px;color:#777'>可点顶部「密码」重新设置 9099 面板密码，或点「刷新」重试；"
                    + "确认手机连的是路由器 Wi-Fi，且浏览器能打开 http://192.168.5.1:9099/</div></body>";
            plusWeb.loadDataWithBaseURL(ZtePlusClient.baseUrl() + "/", html, "text/html", "UTF-8", null);
        } catch (Throwable ignored) {
        }
    }

    /** 把 ZtePlusClient 的会话 Cookie 注入 WebView，再打开 9099 完整面板 */
    private void openPlusPage() {
        plusShown = true;
        web.setVisibility(View.GONE);
        // 父容器必须一起放开，否则里面两个子 View 都不可见，整屏发白
        plusWrap.setVisibility(View.VISIBLE);
        plusTop.setVisibility(View.VISIBLE);
        plusWeb.setVisibility(View.VISIBLE);
        plusWeb.stopLoading();
        // 9099 登录必须放后台线程，别在主线程跑 HttpURLConnection
        new Thread(new Runnable() {
            public void run() {
                final String ck = plus.cookieForWebView();
                runOnUiThread(new Runnable() {
                    public void run() {
                        if (!plusShown) return;
                        try {
                            CookieManager cm = CookieManager.getInstance();
                            cm.setAcceptCookie(true);
                            String base = ZtePlusClient.baseUrl() + "/";
                            // 清掉旧会话 Cookie，避免过期 Cookie 覆盖新登录态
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
                            plusWeb.loadUrl(ZtePlusClient.baseUrl() + "/");
                        } catch (Throwable t) {
                            showPlusError(String.valueOf(t));
                        }
                    }
                });
            }
        }).start();
    }

    private void closePlusPage() {
        plusShown = false;
        plusWeb.stopLoading();
        plusWrap.setVisibility(View.GONE);
        plusTop.setVisibility(View.GONE);
        plusWeb.setVisibility(View.GONE);
        web.setVisibility(View.VISIBLE);
        CookieManager.getInstance().flush();
    }

    /** 原生弹窗设置 9099 面板密码（与路由器管理员密码完全独立） */
    private void askPlusPwd() {
        final EditText et = new EditText(this);
        et.setHint("ZTEPlus 面板密码（非路由器管理员密码）");
        et.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        et.setText(plus.getPassword());
        et.setSelection(et.getText().length());
        new AlertDialog.Builder(this)
                .setTitle("设置 ZTEPlus 面板密码")
                .setMessage("用于 192.168.5.1:9099 的完整面板，不是路由器原厂后台密码或 Wi-Fi 密码。")
                .setView(et)
                .setPositiveButton("保存并登录", new DialogInterface.OnClickListener() {
                    public void onClick(DialogInterface d, int i) {
                        String p = et.getText().toString().trim();
                        plus.setPassword(p);
                        prefs.edit().putString("zteplus_pwd", pack(p)).apply();
                        openPlusPage();
                        web.evaluateJavascript("window.loadZtePlus && window.loadZtePlus()", null);
                    }
                })
                .setNegativeButton("取消", null)
                .show();
    }

    /**
     * 返回键：先交给页面「返回上一级」（关弹层 → 回上一个页面），
     * 页面已经在首页时再退出应用。页面侧 window.__back() 同步返回 true/false。
     */
    private boolean backPending = false;

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK && web != null) {
            if (plusShown) {                       // 先退回主面板，不直接退出应用
                closePlusPage();
                return true;
            }
            if (backPending) return true;          // 连按只处理一次，避免重复退出
            backPending = true;
            web.evaluateJavascript(
                    "(function(){try{return window.__back?window.__back():false}catch(e){return false}})()",
                    new ValueCallback<String>() {
                        @Override
                        public void onReceiveValue(String v) {
                            backPending = false;
                            if (!"true".equals(v)) finish();
                        }
                    });
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    /** 手机切换深色/浅色时（manifest 已声明 configChanges=uiMode，不会重建 Activity） */
    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        boolean dark = isNight();
        if (web != null) {
            web.setBackgroundColor(dark ? 0xFF0C1219 : 0xFFF4F6FA);
            // 页面自己判断是"跟随系统"还是手动指定，这里只负责通知
            web.evaluateJavascript("window.__sysTheme && window.__sysTheme()", null);
        }
        if (plusWeb != null) plusWeb.setBackgroundColor(dark ? 0xFF0C1219 : 0xFFF4F6FA);
    }

    private boolean isNight() {
        int mode = getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK;
        return mode == Configuration.UI_MODE_NIGHT_YES;
    }

    /**
     * 路由器密码要留在本地才能"清理后台后不用重登"。
     * SharedPreferences 本来就在应用私有目录，这里再叠一层异或+Base64，
     * 挡住用备份/文件管理器直接翻出明文的情况。
     */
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

    /** 手机型号、系统、屏幕、内核、网络、本机 IP —— 系统设置里的「本机信息」 */
    private String sysInfoJson() {
        JSONObject out = new JSONObject();
        try {
            JSONObject app = new JSONObject();
            try {
                PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
                app.put("ver", pi.versionName == null ? "" : pi.versionName);
                app.put("code", String.valueOf(pi.versionCode));
            } catch (PackageManager.NameNotFoundException ignored) {
            }
            app.put("pkg", getPackageName());
            out.put("app", app);

            JSONObject ph = new JSONObject();
            ph.put("brand", cap(Build.BRAND));
            ph.put("model", Build.MODEL == null ? "" : Build.MODEL);
            ph.put("android", Build.VERSION.RELEASE == null ? "" : Build.VERSION.RELEASE);
            ph.put("sdk", Build.VERSION.SDK_INT);
            DisplayMetrics dm = getResources().getDisplayMetrics();
            ph.put("screen", dm.widthPixels + "×" + dm.heightPixels + " · " + dm.densityDpi + "dpi");
            ph.put("engine", engineOf(WebSettings.getDefaultUserAgent(this)));
            if (Build.SUPPORTED_ABIS != null && Build.SUPPORTED_ABIS.length > 0) {
                ph.put("abi", Build.SUPPORTED_ABIS[0]);
            }
            ph.put("net", netText());
            ph.put("ip", localIp());
            ph.put("uptime", spanText((SystemClock.elapsedRealtime() - appStartMs) / 1000));
            out.put("phone", ph);

            JSONObject host = new JSONObject();
            host.put("kind", "手机 App");
            host.put("client", prefs.getString("host", "192.168.5.1"));
            out.put("host", host);

            out.put("ok", true);
            out.put("ts", System.currentTimeMillis() / 1000);
        } catch (Throwable t) {
            try {
                out.put("ok", false);
                out.put("error", String.valueOf(t));
            } catch (Throwable ignored) {
            }
        }
        return out.toString();
    }

    private static String cap(String s) {
        if (s == null || s.isEmpty()) return "";
        return Character.toUpperCase(s.charAt(0)) + s.substring(1);
    }

    private static String engineOf(String ua) {
        if (ua == null) return "WebView";
        Matcher m = Pattern.compile("Chrome/(\\d+)").matcher(ua);
        return m.find() ? ("Chrome " + m.group(1)) : "WebView";
    }

    private static String spanText(long sec) {
        long d = sec / 86400, h = (sec % 86400) / 3600, mi = (sec % 3600) / 60;
        if (d > 0) return d + " 天 " + h + " 小时";
        if (h > 0) return h + " 小时 " + mi + " 分";
        return mi + " 分钟";
    }

    private String netText() {
        try {
            ConnectivityManager cm = (ConnectivityManager) getSystemService(CONNECTIVITY_SERVICE);
            NetworkInfo ni = cm.getActiveNetworkInfo();
            if (ni == null || !ni.isConnected()) return "离线";
            if (ni.getType() == ConnectivityManager.TYPE_WIFI) return "Wi-Fi";
            if (ni.getType() == ConnectivityManager.TYPE_MOBILE) {
                String sub = ni.getSubtypeName();
                return sub == null || sub.isEmpty() ? "移动数据" : "移动数据 " + sub;
            }
            String name = ni.getTypeName();
            return name == null ? "其他" : name;
        } catch (Throwable e) {
            return "未知";
        }
    }

    /** 优先取 wlan0 的 IPv4，没有就取第一个非回环地址 */
    private String localIp() {
        try {
            String fallback = "";
            List<NetworkInterface> all = Collections.list(NetworkInterface.getNetworkInterfaces());
            for (NetworkInterface ni : all) {
                if (!ni.isUp() || ni.isLoopback()) continue;
                for (InetAddress a : Collections.list(ni.getInetAddresses())) {
                    if (a.isLoopbackAddress() || a instanceof Inet6Address) continue;
                    String ip = a.getHostAddress();
                    if (ip == null) continue;
                    if (ni.getName() != null && ni.getName().startsWith("wlan")) return ip;
                    if (fallback.isEmpty()) fallback = ip;
                }
            }
            return fallback;
        } catch (Throwable e) {
            return "";
        }
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            web.removeJavascriptInterface("Z");
            web.destroy();
        }
        if (plusWeb != null) {
            plusWeb.stopLoading();
            plusWeb.destroy();
        }
        super.onDestroy();
    }

    /**
     * 页面里的 alert / confirm / prompt 必须由这里接管，
     * 默认实现直接返回 false，会导致"保存""重启"这类二次确认永远拿不到"确定"。
     */
    private class Chrome extends WebChromeClient {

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
        public boolean onJsPrompt(WebView v, String url, String message, String defaultValue,
                                  final JsPromptResult r) {
            final EditText et = new EditText(MainActivity.this);
            et.setInputType(InputType.TYPE_CLASS_TEXT);
            et.setText(defaultValue == null ? "" : defaultValue);
            et.setSelection(et.getText().length());
            new AlertDialog.Builder(MainActivity.this)
                    .setMessage(message)
                    .setView(et)
                    .setPositiveButton("确定", new DialogInterface.OnClickListener() {
                        public void onClick(DialogInterface d, int i) {
                            r.confirm(et.getText().toString());
                        }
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
    }

    /**
     * JS 侧：Z.invoke(id, method, arg)
     * 所有网络请求放在后台线程，结果通过 evaluateJavascript 回调回页面。
     */
    private class Bridge {

        /** 页面 <head> 里同步调用：系统是否深色。同步返回，避免深色手机先白闪一下。 */
        @android.webkit.JavascriptInterface
        public String sysTheme() {
            return isNight() ? "dark" : "light";
        }

        @android.webkit.JavascriptInterface
        public void invoke(final int id, final String method, final String arg) {
            new Thread(new Runnable() {
                public void run() {
                    String out;
                    try {
                        out = dispatch(method, arg);
                        afterCall(method, arg, out);
                    } catch (Throwable t) {
                        out = "{\"ok\":false,\"error\":" + ZteClient.jstr(String.valueOf(t)) + "}";
                    }
                    final String js = "window.__cb(" + id + ", " + JSONObject.quote(out) + ")";
                    runOnUiThread(new Runnable() {
                        public void run() {
                            if (web != null) web.evaluateJavascript(js, null);
                        }
                    });
                }
            }).start();
        }

        /**
         * 每次原生调用结束后把会话写回本地：
         * 路由器每次响应都会轮换令牌，所以拿到新令牌就要立刻存，不能只在登录时存一次。
         */
        private void afterCall(String method, String arg, String out) {
            try {
                if ("logout".equals(method)) {
                    prefs.edit().remove("session").remove("pwd").apply();
                    return;
                }
                if ("state".equals(method) || "diag".equals(method)
                        || "sysinfo".equals(method) || "theme".equals(method)
                        || "zteplus".equals(method) || "zteplusPwd".equals(method)
                        || "zteplusOpen".equals(method)) {
                    return;
                }
                if ("login".equals(method)) {
                    if (out == null || !out.contains("\"ok\":true")) return;
                    prefs.edit().putString("pwd", pack(arg)).apply();
                } else if (out == null || out.contains("\"logged\":false")) {
                    return;                      // 没登进去就别把废会话存下来
                }
                prefs.edit().putString("session", client.exportSession()).apply();
            } catch (Throwable ignored) {
            }
        }

        private String dispatch(String method, String arg) {
            if ("state".equals(method)) return client.stateJson();
            if ("resume".equals(method)) return client.resumeJson();
            if ("all".equals(method)) return client.allJson();
            if ("theme".equals(method)) return "{\"ok\":true,\"dark\":" + isNight() + "}";
            if ("sysinfo".equals(method)) return sysInfoJson();
            if ("login".equals(method)) return client.loginJson(arg);
            if ("wifiPwd".equals(method)) return client.wifiPwdJson(arg);
            if ("saveWifi".equals(method)) return client.saveWifiJson(arg);
            if ("reboot".equals(method)) return client.rebootJson();
            if ("diag".equals(method)) return client.diagJson();
            if ("device".equals(method)) return client.deviceJson(arg);
            if ("limits".equals(method)) return client.limitsJson();
            if ("setLimit".equals(method)) return client.setLimitJson(arg);
            if ("security".equals(method)) return client.securityJson();
            if ("securityMode".equals(method)) return client.securityModeJson(arg);
            if ("securityAcl".equals(method)) return client.aclJson(arg);
            if ("securityAuth".equals(method)) return client.securityAuthJson(arg);
            if ("lan".equals(method)) return client.lanJson();
            if ("lanSet".equals(method)) return client.lanSetJson(arg);
            if ("bind".equals(method)) return client.bindJson(arg);
            if ("sysStat".equals(method)) return client.sysStatJson();
            if ("zteplus".equals(method)) return plus.json();
            if ("zteplusOpen".equals(method)) {
                runOnUiThread(new Runnable() {
                    public void run() { openPlusPage(); }
                });
                return "{\"ok\":true}";
            }
            if ("zteplusPwd".equals(method)) {
                String pwd = "";
                try {
                    JSONObject o = new JSONObject(arg == null ? "{}" : arg);
                    pwd = o.optString("password", "").trim();
                } catch (Exception ignored) {
                }
                plus.setPassword(pwd);
                prefs.edit().putString("zteplus_pwd", pack(pwd)).apply();
                if (plusShown) openPlusPage();
                return plus.json();
            }
            if ("net".equals(method)) return client.netJson();
            if ("port".equals(method)) return client.portJson(arg);
            if ("wifimgr".equals(method)) return client.wifiMgrJson();
            if ("optimize".equals(method)) return client.optimizeJson();
            if ("netdiag".equals(method)) return client.netDiagJson();
            if ("speedtest".equals(method)) return client.speedTestJson(arg);
            if ("speednodes".equals(method)) return client.speedNodesJson();
            if ("ont".equals(method)) return client.ontJson(arg);
            if ("relogin".equals(method)) return client.reloginForce();
            if ("ports".equals(method)) return client.portsLiveJson();
            if ("portsraw".equals(method)) return client.portsRawJson();
            if ("dualwan".equals(method)) return client.dualwanJson();
            if ("model".equals(method)) return client.modelJson();
            if ("compat".equals(method)) return client.compatJson();
            if ("mesh".equals(method)) return client.meshJson();
            if ("meshSet".equals(method)) return client.meshSetJson(arg);
            if ("secFw".equals(method)) return client.secFwJson();
            if ("secFwSet".equals(method)) return client.secFwSetJson(arg);
            if ("compatRedetect".equals(method)) return client.compatRedetect();
            if ("dualwanset".equals(method)) return client.dualwanSetJson(arg);
            if ("adminpwd".equals(method)) return client.adminPwdJson(arg);
            if ("openUrl".equals(method)) {
                // 光猫管理页这种外部地址交给系统浏览器
                try {
                    android.content.Intent it = new android.content.Intent(
                            android.content.Intent.ACTION_VIEW,
                            android.net.Uri.parse(arg == null ? "" : arg.trim()));
                    it.addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK);
                    MainActivity.this.startActivity(it);
                    return "{\"ok\":true}";
                } catch (Throwable t) {
                    return "{\"ok\":false,\"error\":" + ZteClient.jstr(String.valueOf(t)) + "}";
                }
            }
            if ("wifimgrSet".equals(method)) return client.wifiMgrSetJson(arg);
            if ("conn".equals(method)) return client.connJson();
            if ("pick".equals(method)) {
                String r = client.pickJson();
                prefs.edit().putString("hostKind", client.getHostKind()).apply();
                return r;
            }
            if ("setConn".equals(method)) {
                String r = client.setConnJson(arg);
                JSONObject o;
                try { o = new JSONObject(r); } catch (Exception e) { o = new JSONObject(); }
                prefs.edit()
                        .putString("hostLocal", o.optString("local", "192.168.5.1"))
                        .putString("hostRemote", o.optString("remote", ""))
                        .putString("host", o.optString("host", "192.168.5.1"))
                        .putString("hostKind", o.optString("kind", "lan"))
                        .putString("session", "")
                        .apply();
                return r;
            }
            if ("setHost".equals(method)) {
                String h = arg == null ? "" : arg.trim();
                if (h.isEmpty()) return "{\"ok\":false,\"error\":\"地址不能为空\"}";
                String lo = ZteClient.cleanHost(h, "192.168.5.1");
                client.setCandidates(lo, prefs.getString("hostRemote", ""), "");
                prefs.edit().putString("hostLocal", lo).putString("host", lo)
                        .putString("hostKind", "lan").putString("session", "").apply();
                return "{\"ok\":true,\"host\":" + ZteClient.jstr(lo) + "}";
            }
            if ("logout".equals(method)) {
                client.forget();
                return "{\"ok\":true}";
            }
            return "{\"ok\":false,\"error\":" + ZteClient.jstr("未知方法 " + method) + "}";
        }
    }
}
