// COMPILE-ONLY STUB (never packaged); see android_compile_check.sh. The real class implements BinaryMessenger.
package io.flutter.embedding.engine.dart;

import androidx.annotation.NonNull;
import io.flutter.plugin.common.BinaryMessenger;

public abstract class DartExecutor implements BinaryMessenger {
  @NonNull
  public BinaryMessenger getBinaryMessenger() { return this; }
}
