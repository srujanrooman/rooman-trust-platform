package com.rooman.trust.rooman_trust_vault

import android.os.Bundle
import android.view.WindowManager
import io.flutter.embedding.android.FlutterActivity

class MainActivity : FlutterActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Prevent screenshots and hide sensitive Vault content from OS app switcher thumbnails.
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
    }
}
