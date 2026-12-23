import 'package:flutter/material.dart';

/// Midnight-violet visual system with translucent, glass-inspired surfaces.
class AppTheme {
  AppTheme._();

  static const seed = Color(0xFF9B7BFF);
  static const midnight = Color(0xFF090817);
  static const deepViolet = Color(0xFF17122F);
  static const violet = Color(0xFF9B7BFF);
  static const lilac = Color(0xFFD7C9FF);

  /// Class cards. The text on them uses the scheme's on-container colours, so light mode needs light cards.
  static Color labContainer(ColorScheme cs) =>
      cs.brightness == Brightness.dark ? const Color(0xFF29204B) : cs.tertiaryContainer;
  static Color lectureContainer(ColorScheme cs) =>
      cs.brightness == Brightness.dark ? const Color(0xFF211B3D) : cs.primaryContainer;

  static ThemeData light() => _build(Brightness.light);
  static ThemeData dark() => _build(Brightness.dark);

  static ThemeData _build(Brightness brightness) {
    final dark = brightness == Brightness.dark;
    final cs = ColorScheme.fromSeed(
      seedColor: seed,
      brightness: brightness,
      primary: dark ? const Color(0xFFB49AFF) : const Color(0xFF7050C8),
      secondary: dark ? const Color(0xFFDA9BFF) : const Color(0xFF9867D9),
      surface: dark ? const Color(0xFF17142A) : const Color(0xFFF7F4FF),
    );
    final base = ThemeData(
      useMaterial3: true,
      colorScheme: cs,
      scaffoldBackgroundColor: dark ? midnight : const Color(0xFFF3F0FF),
      brightness: brightness,
    );
    final border = (dark ? const Color(0xFFB8A2FF) : const Color(0xFF8C70D4)).withValues(alpha: dark ? .25 : .22);
    final fill = dark ? Colors.white.withValues(alpha: .065) : Colors.white.withValues(alpha: .76);
    final shape = RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(22),
      side: BorderSide(color: border, width: 1),
    );
    return base.copyWith(
      appBarTheme: AppBarTheme(
        centerTitle: false,
        backgroundColor: dark ? const Color(0xCC100D22) : const Color(0xDDF8F5FF),
        foregroundColor: dark ? const Color(0xFFF4F0FF) : const Color(0xFF241B3D),
        elevation: 0,
        surfaceTintColor: Colors.transparent,
      ),
      cardTheme: CardThemeData(
        elevation: dark ? 8 : 3,
        shadowColor: const Color(0xFF8D6BFF).withValues(alpha: dark ? .18 : .10),
        color: dark ? const Color(0xB51C1736) : const Color(0xDDFCFBFF),
        surfaceTintColor: Colors.transparent,
        shape: shape,
        margin: const EdgeInsets.symmetric(vertical: 7),
      ),
      inputDecorationTheme: InputDecorationTheme(
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(18), borderSide: BorderSide(color: border)),
        enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(18), borderSide: BorderSide(color: border)),
        focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(18), borderSide: BorderSide(color: cs.primary, width: 1.8)),
        errorBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(18), borderSide: BorderSide(color: cs.error)),
        focusedErrorBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(18), borderSide: BorderSide(color: cs.error, width: 1.8)),
        filled: true,
        fillColor: fill,
        contentPadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 19),
        hintStyle: TextStyle(color: cs.onSurface.withValues(alpha: .48)),
        labelStyle: TextStyle(color: cs.onSurface.withValues(alpha: .78)),
      ),
      dropdownMenuTheme: DropdownMenuThemeData(
        inputDecorationTheme: InputDecorationTheme(filled: true, fillColor: fill),
        menuStyle: MenuStyle(
          backgroundColor: WidgetStatePropertyAll(dark ? const Color(0xF21B1634) : const Color(0xF7FFFFFF)),
          elevation: const WidgetStatePropertyAll(14),
          shape: WidgetStatePropertyAll(RoundedRectangleBorder(borderRadius: BorderRadius.circular(18), side: BorderSide(color: border))),
        ),
      ),
      segmentedButtonTheme: SegmentedButtonThemeData(
        style: ButtonStyle(
          visualDensity: VisualDensity.compact,
          padding: const WidgetStatePropertyAll(EdgeInsets.symmetric(horizontal: 13, vertical: 12)),
          foregroundColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? (dark ? Colors.white : const Color(0xFF342454)) : cs.onSurface.withValues(alpha: .75)),
          backgroundColor: WidgetStateProperty.resolveWith((s) => s.contains(WidgetState.selected) ? cs.primary.withValues(alpha: .28) : fill),
          side: WidgetStatePropertyAll(BorderSide(color: border)),
        ),
      ),
      filledButtonTheme: FilledButtonThemeData(
        style: FilledButton.styleFrom(
          minimumSize: const Size.fromHeight(54),
          backgroundColor: dark ? const Color(0xFF8060D8) : const Color(0xFF7050C8),
          foregroundColor: Colors.white,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
          elevation: 5,
          shadowColor: const Color(0xFF9B7BFF).withValues(alpha: .32),
        ),
      ),
      outlinedButtonTheme: OutlinedButtonThemeData(style: OutlinedButton.styleFrom(shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)), side: BorderSide(color: border))),
      chipTheme: base.chipTheme.copyWith(shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)), backgroundColor: fill),
      snackBarTheme: const SnackBarThemeData(behavior: SnackBarBehavior.floating),
      dividerTheme: DividerThemeData(color: border),
      visualDensity: VisualDensity.standard,
    );
  }
}
