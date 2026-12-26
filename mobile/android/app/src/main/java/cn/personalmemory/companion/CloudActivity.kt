package cn.personalmemory.companion

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.webkit.*
import android.widget.*
import java.net.HttpURLConnection
import java.net.URL
import java.io.File
import org.json.JSONObject

/** Full shared workspace, with ordinary HttpOnly web login and no JavaScript interface. */
class CloudActivity:Activity() {
    private lateinit var web:WebView
    private lateinit var endpoint:String
    private var uploads:ValueCallback<Array<Uri>>?=null
    private var port:WebMessagePort?=null
    private var output:java.io.OutputStream?=null
    private var temp:File?=null
    private var expected=0L;private var received=0L;private var sequence=0
    private var filename="download";private var mime="application/octet-stream"
    private var remote:String?=null
    override fun onCreate(state:Bundle?) {
        super.onCreate(state)
        try {endpoint=Protocol.endpoint(Credentials(this).load()?.getString("endpoint")?:intent.getStringExtra("endpoint").orEmpty(),BuildConfig.DEBUG)}
        catch(_:Exception){Toast.makeText(this,"请先设置有效的HTTPS云端地址",Toast.LENGTH_LONG).show();finish();return}
        val root=LinearLayout(this).apply {orientation=LinearLayout.VERTICAL;setBackgroundColor(Color.rgb(255,252,246))}
        root.setOnApplyWindowInsetsListener{v,i->if(android.os.Build.VERSION.SDK_INT>=30){val b=i.getInsets(android.view.WindowInsets.Type.systemBars());v.setPadding(b.left,b.top,b.right,b.bottom)};i}
        val toolbar=LinearLayout(this)
        toolbar.addView(Button(this).apply{text="返回手机工作台";setOnClickListener{finish()}})
        toolbar.addView(Button(this).apply{text="刷新";setOnClickListener{web.reload()}})
        root.addView(toolbar)
        web=WebView(this);root.addView(web,LinearLayout.LayoutParams(-1,0,1f));setContentView(root)
        web.settings.apply {
            javaScriptEnabled=true;domStorageEnabled=true;allowFileAccess=false;allowContentAccess=false
            mixedContentMode=WebSettings.MIXED_CONTENT_NEVER_ALLOW;safeBrowsingEnabled=true
            setSupportMultipleWindows(false);javaScriptCanOpenWindowsAutomatically=false
        }
        CookieManager.getInstance().setAcceptCookie(true);CookieManager.getInstance().setAcceptThirdPartyCookies(web,false)
        web.webViewClient=object:WebViewClient() {
            override fun shouldOverrideUrlLoading(view:WebView,request:WebResourceRequest):Boolean {
                if(sameOrigin(request.url.toString()))return false
                if(request.isForMainFrame&&request.url.scheme=="https")AlertDialog.Builder(this@CloudActivity)
                    .setTitle("在浏览器打开外部链接？").setMessage(request.url.host).setNegativeButton("取消",null)
                    .setPositiveButton("打开"){_,_->startActivity(Intent(Intent.ACTION_VIEW,request.url))}.show()
                return true
            }
            override fun onPageFinished(view:WebView,url:String) {
                if(!sameOrigin(url))return
                CookieManager.getInstance().flush();installDownloads()
            }
            override fun onReceivedSslError(view:WebView,handler:android.webkit.SslErrorHandler,error:android.net.http.SslError) {
                handler.cancel();Toast.makeText(this@CloudActivity,"HTTPS证书校验失败，连接已阻止",Toast.LENGTH_LONG).show()
            }
        }
        web.webChromeClient=object:WebChromeClient() {
            override fun onShowFileChooser(view:WebView,callback:ValueCallback<Array<Uri>>,params:FileChooserParams):Boolean {
                uploads?.onReceiveValue(null);uploads=callback
                val choose=Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                choose.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,params.mode==FileChooserParams.MODE_OPEN_MULTIPLE)
                startActivityForResult(choose,41);return true
            }
        }
        web.setDownloadListener { url,_,disposition,type,_->
            if(!sameOrigin(url)){Toast.makeText(this,"请使用页面内导出按钮保存此文件",Toast.LENGTH_LONG).show();return@setDownloadListener}
            if(output!=null||remote!=null||temp!=null){Toast.makeText(this,"请先完成当前保存",Toast.LENGTH_SHORT).show();return@setDownloadListener}
            remote=url;chooseSave(URLUtil.guessFileName(url,disposition,type),type?:"application/octet-stream")
        }
        web.loadUrl(endpoint+"/#"+(intent.getStringExtra("view")?.takeIf{Regex("[a-z-]+").matches(it)}?:"chat"))
    }
    private fun sameOrigin(raw:String):Boolean = try {
        val u=Uri.parse(raw);val base=Uri.parse(endpoint)
        u.scheme==base.scheme&&u.host==base.host&&(if(u.port<0)443 else u.port)==(if(base.port<0)443 else base.port)&&u.userInfo==null
    }catch(_:Exception){false}
    private fun chooseSave(name:String,type:String) {
        filename=name.replace(Regex("[^\\p{L}\\p{N}._ -]"),"_").take(100).ifBlank{"download"}
        mime=type.takeIf{Regex("[A-Za-z0-9.+_-]+/[A-Za-z0-9.+_-]+").matches(it)}?:"application/octet-stream"
        startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType(mime).putExtra(Intent.EXTRA_TITLE,filename),42)
    }
    private fun installDownloads() {
        port?.close();val channel=web.createWebMessageChannel();port=channel[0]
        channel[0].setWebMessageCallback(object:WebMessagePort.WebMessageCallback(){
            override fun onMessage(port:WebMessagePort,message:WebMessage) {
                try {
                    val raw=message.data?:return;require(raw.length<=100000)
                    val d=JSONObject(raw)
                    when(d.getString("type")) {
                        "start" -> {
                            check(output==null&&temp==null&&remote==null){"请先完成当前保存"}
                            expected=d.getLong("size");require(expected in 0..20*1024*1024L)
                            received=0;sequence=0;filename=d.getString("name");mime=d.getString("mime")
                            temp=File.createTempFile("pm-export-",".tmp",cacheDir);output=temp!!.outputStream()
                        }
                        "chunk" -> {
                            check(output!=null&&d.getInt("sequence")==sequence++)
                            val bytes=android.util.Base64.decode(d.getString("data"),android.util.Base64.DEFAULT)
                            received+=bytes.size;require(received<=expected);output!!.write(bytes)
                        }
                        "finish" -> {
                            check(output!=null&&received==expected);output!!.close();output=null
                            chooseSave(filename,mime)
                        }
                        "abort" -> {output?.close();output=null;temp?.delete();temp=null}
                        else -> error("Invalid download message")
                    }
                }catch(_:Exception){output?.close();output=null;temp?.delete();temp=null;Toast.makeText(this@CloudActivity,"导出未完成，请重试；移动端单文件导出上限20MB",Toast.LENGTH_LONG).show()}
            }
        })
        // A transferred MessagePort is exposed only to the trusted top document;
        // no addJavascriptInterface is made visible to arbitrary frames.
        val script=assets.open("cloud-downloads.js").bufferedReader().use {it.readText()}
        web.evaluateJavascript(script) {web.postWebMessage(WebMessage("pm-download-port",arrayOf(channel[1])),Uri.parse(endpoint))}
    }
    @Deprecated("Platform compatibility callback")
    override fun onActivityResult(request:Int,result:Int,data:Intent?) {
        super.onActivityResult(request,result,data)
        if(request==41) {
            val chosen=if(result==RESULT_OK&&data!=null) data.clipData?.let{c->Array(c.itemCount){c.getItemAt(it).uri}}?:data.data?.let{arrayOf(it)} else null
            uploads?.onReceiveValue(chosen);uploads=null;return
        }
        if(request!=42)return
        val uri=data?.data
        if(result!=RESULT_OK||uri==null||uri.scheme!="content"){temp?.delete();temp=null;remote=null;return}
        val file=temp;temp=null;val url=remote;remote=null
        val cookie=if(url!=null)CookieManager.getInstance().getCookie(url) else null
        Thread {
            try {
                contentResolver.openOutputStream(uri,"w")!!.use { target ->
                    if(file!=null)file.inputStream().use{it.copyTo(target)}
                    else {
                        require(url!=null&&sameOrigin(url))
                        val c=URL(url).openConnection() as HttpURLConnection
                        try {
                            c.instanceFollowRedirects=false;c.connectTimeout=15000;c.readTimeout=60000
                            if(cookie!=null)c.setRequestProperty("Cookie",cookie)
                            check(c.responseCode==200)
                            c.inputStream.use{input->val buf=ByteArray(65536);var size=0L;while(true){val n=input.read(buf);if(n<0)break;size+=n;check(size<=200*1024*1024L);target.write(buf,0,n)}}
                        }finally{c.disconnect()}
                    }
                }
                runOnUiThread{Toast.makeText(this,"文件已保存",Toast.LENGTH_LONG).show()}
            }catch(_:Exception){runOnUiThread{Toast.makeText(this,"保存未完成，请检查网络和文件后重试",Toast.LENGTH_LONG).show()}}
            finally{file?.delete()}
        }.start()
    }
    @Deprecated("Platform compatibility callback")
    override fun onBackPressed(){if(web.canGoBack())web.goBack() else finish()}
    override fun onDestroy(){uploads?.onReceiveValue(null);port?.close();output?.close();temp?.delete();if(::web.isInitialized)web.destroy();super.onDestroy()}
}
