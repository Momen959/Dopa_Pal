# Parked modules

These were written for parts that are not in the build, and are not compiled by
the Arduino build (only the sketch folder root and `src/` are). They are kept
here because they will be useful later, not because they run.

- `gc9a01/`: hand-written driver for a 1.28" round GC9A01 SPI panel, with a
  ring/countdown UI. Replaced by `display_ssd1306.cpp` for the borrowed OLED.
  The round layout in the OLED module is deliberately circle-safe so this swap
  stays easy.
- `max98357a/`: I2S amplifier with generated tone patterns. Replaced by the
  single-pin buzzer in `buzzer.cpp`.

Both are compile-checked only in the sense that they built when they lived in
the sketch root; they have not been run.

Note: these two modules still reference the old `PIN_LCD_*` and `PIN_AMP_*`
names, which were removed from `config.h` when the OLED and buzzer replaced
them. If you revive one, put those pins back in `config.h` first.
