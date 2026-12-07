// STM32 side of "LLM on Q" (Arduino UNO Q).
// Python (python/main.py) decides what to do and calls these over the Bridge:
//   show_text("Hi")   -> text on the built-in 8x13 LED matrix
//   show_text_at("x:text") -> one frame of scrolling text (python/skill_api.py scroll())
//   show_symbol(n)    -> 0 clear, 1 check, 2 cross, 3 dash, 4 heart, 5 smile, 6 star
//   set_led(1/0)      -> the board's user LED
#include "ArduinoGraphics.h"
#include "Arduino_LED_Matrix.h"
#include "Arduino_RouterBridge.h"

const bool LED_ACTIVE_LOW = false;   // flip this if the LED is lit when it should be off

Arduino_LED_Matrix matrix;

void show_text(String text) {
  int width = text.length() * 6 - 1;           // Font_5x7: 5 pixels per character + 1 gap
  matrix.clear();
  matrix.beginText(width < 13 ? (13 - width) / 2 : 0, 0, 127, 127, 127);
  matrix.print(text);
  matrix.endText();
}

// One frame of scrolling text. Python sends "x:text" (x = column of the first letter, can be negative).
void show_text_at(String arg) {
  int colon = arg.indexOf(':');
  if (colon < 0) return;
  int x = arg.substring(0, colon).toInt();
  String text = arg.substring(colon + 1);
  matrix.clear();
  matrix.beginText(x, 0, 127, 127, 127);
  matrix.print(text);
  matrix.endText();
}

void show_symbol(int symbol) {
  matrix.clear();
  if (symbol == 0) return;
  matrix.beginDraw();
  matrix.stroke(255, 255, 255);
  if (symbol == 1) {                           // check mark
    matrix.line(2, 4, 5, 7);
    matrix.line(5, 7, 11, 0);
    matrix.line(3, 4, 5, 6);
  } else if (symbol == 2) {                    // cross
    matrix.line(3, 0, 9, 7);
    matrix.line(9, 0, 3, 7);
    matrix.line(4, 0, 10, 7);
    matrix.line(10, 0, 4, 7);
  } else if (symbol == 3) {                    // dash
    matrix.line(4, 4, 8, 4);
  } else if (symbol == 4) {                    // heart
    matrix.line(3, 0, 4, 0);  matrix.line(8, 0, 9, 0);
    matrix.line(2, 1, 5, 1);  matrix.line(7, 1, 10, 1);
    matrix.line(2, 2, 10, 2); matrix.line(2, 3, 10, 3);
    matrix.line(3, 4, 9, 4);  matrix.line(4, 5, 8, 5);
    matrix.line(5, 6, 7, 6);  matrix.point(6, 7);
  } else if (symbol == 5) {                    // smile
    matrix.point(4, 1); matrix.point(4, 2);
    matrix.point(8, 1); matrix.point(8, 2);
    matrix.point(2, 4); matrix.point(3, 5);
    matrix.line(4, 6, 8, 6);
    matrix.point(9, 5); matrix.point(10, 4);
  } else if (symbol == 6) {                    // star
    matrix.point(6, 0);
    matrix.line(5, 1, 7, 1);
    matrix.line(2, 2, 10, 2);
    matrix.line(3, 3, 9, 3);
    matrix.line(4, 4, 8, 4);
    matrix.line(4, 5, 8, 5);
    matrix.line(3, 6, 5, 6);  matrix.line(7, 6, 9, 6);
    matrix.line(2, 7, 3, 7);  matrix.line(9, 7, 10, 7);
  }
  matrix.endDraw();
}

void set_led(int on) {
  bool level = (on != 0) != LED_ACTIVE_LOW;
  digitalWrite(LED_BUILTIN, level ? HIGH : LOW);
}

void setup() {
  pinMode(LED_BUILTIN, OUTPUT);
  set_led(0);
  matrix.begin();
  matrix.textFont(Font_5x7);
  matrix.clear();
  Bridge.begin();
  Bridge.provide("show_text", show_text);
  Bridge.provide("show_text_at", show_text_at);
  Bridge.provide("show_symbol", show_symbol);
  Bridge.provide("set_led", set_led);
}

void loop() {
}
