import 'package:flutter/material.dart';

class RoomanColors {
  static const brand = Color(0xFF1A1C1E);
  static const brandGreenDeep = Color(0xFF2D7A3E);
  static const brandGreen = Color(0xFF4EBF5B);
  static const brandBlue = Color(0xFF508CCC);
  static const brandRed = Color(0xFFE85338);
  static const brandOrange = Color(0xFFF79E33);
  static const brandWarm = Color(0xFFF9D460);
  static const surface = Color(0xFFEFEFEF);
  static const surfaceElevated = Color(0xFFFFFFFF);
  static const inkMuted = Color(0xFF4B5563);
  static const border = Color(0xFFD4D4D8);
}

ThemeData buildRoomanTheme() {
  return ThemeData(
    useMaterial3: true,
    colorScheme: ColorScheme.fromSeed(
      seedColor: RoomanColors.brandGreenDeep,
      primary: RoomanColors.brand,
      secondary: RoomanColors.brandGreenDeep,
      surface: RoomanColors.surface,
      error: RoomanColors.brandRed,
    ),
    scaffoldBackgroundColor: RoomanColors.surface,
    appBarTheme: const AppBarTheme(
      backgroundColor: RoomanColors.brand,
      foregroundColor: Colors.white,
      elevation: 0,
    ),
    cardTheme: CardThemeData(
      color: RoomanColors.surfaceElevated,
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(16),
        side: const BorderSide(color: RoomanColors.border),
      ),
    ),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: RoomanColors.surfaceElevated,
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(12),
        borderSide: const BorderSide(color: RoomanColors.border),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        backgroundColor: RoomanColors.brand,
        foregroundColor: Colors.white,
        shape: const StadiumBorder(),
      ),
    ),
  );
}
