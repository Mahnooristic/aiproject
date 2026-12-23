// COMPILE-ONLY STUB (never packaged). Only the members MainActivity uses, with the signatures of the real
// io.flutter.embedding.android.FlutterActivity; android_compile_check.sh verifies them against its source.
package io.flutter.embedding.android;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import io.flutter.embedding.engine.FlutterEngine;

public class FlutterActivity extends Activity {
  @Override
  protected void onCreate(@Nullable Bundle savedInstanceState) {}

  @Override
  protected void onResume() {}

  @Override
  protected void onNewIntent(@NonNull Intent intent) {}

  @Override
  protected void onDestroy() {}

  public void configureFlutterEngine(@NonNull FlutterEngine flutterEngine) {}
}
