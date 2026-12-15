// Identité visuelle de la clé : dégradé de la marque (#FF8A3D > #FF4F8B > #A259FF > #4F7BFF), logo dessiné avec des
// primitives GFX, barre de progression et traits. Inclus par screen.cpp seulement.
#pragma once
#include <Adafruit_GFX.h>
#include <Adafruit_SPITFT.h>

constexpr uint16_t c565(uint8_t r, uint8_t g, uint8_t b) { return (uint16_t)((r & 0xF8) << 8 | (g & 0xFC) << 3 | b >> 3); }

struct Rgb { uint8_t r, g, b; };
static const Rgb BRAND[4] = {{0xFF, 0x8A, 0x3D}, {0xFF, 0x4F, 0x8B}, {0xA2, 0x59, 0xFF}, {0x4F, 0x7B, 0xFF}};
static const uint16_t BRAND_STOP[4] = {0, 350, 700, 1000};  // positions des étapes (‰), comme le linearGradient du logo
// Les mêmes étapes en RGB565 (le dégradé est interpolé en RGB888 puis converti : voir brandAt).
static const uint16_t BRAND565[4] = {c565(0xFF, 0x8A, 0x3D), c565(0xFF, 0x4F, 0x8B), c565(0xA2, 0x59, 0xFF), c565(0x4F, 0x7B, 0xFF)};

static inline Rgb brandRgb(int t) {  // t en ‰ (0..1000)
  t = t < 0 ? 0 : t > 1000 ? 1000 : t;
  int i = t < BRAND_STOP[1] ? 0 : t < BRAND_STOP[2] ? 1 : 2;
  int span = BRAND_STOP[i + 1] - BRAND_STOP[i], k = t - BRAND_STOP[i];
  const Rgb &a = BRAND[i], &b = BRAND[i + 1];
  return {(uint8_t)(a.r + (b.r - a.r) * k / span), (uint8_t)(a.g + (b.g - a.g) * k / span), (uint8_t)(a.b + (b.b - a.b) * k / span)};
}
static inline uint16_t brandAt(int t) { Rgb c = brandRgb(t); return c565(c.r, c.g, c.b); }
static inline uint16_t mixWhite(Rgb c, int amt) {  // amt 0..255 : éclaircit vers le blanc
  return c565(c.r + (255 - c.r) * amt / 255, c.g + (255 - c.g) * amt / 255, c.b + (255 - c.b) * amt / 255);
}

// Rectangle plein, dégradé horizontal sur sa largeur (w <= 160) : une seule fenêtre d'adressage, une ligne répétée.
static void fillBrandRect(Adafruit_SPITFT& d, int x, int y, int w, int h) {
  uint16_t row[160];
  for (int i = 0; i < w; i++) row[i] = brandAt(i * 1000 / (w > 1 ? w - 1 : 1));
  d.startWrite();
  d.setAddrWindow(x, y, w, h);
  for (int j = 0; j < h; j++) d.writePixels(row, w);
  d.endWrite();
}

// Barre de progression : remplissage dégradé fixe sur toute la largeur + reflet qui glisse sur la partie remplie.
// Redessine seulement la zone de la barre (une transaction SPI, w*h pixels).
static void brandBar(Adafruit_SPITFT& d, int x, int y, int w, int h, int fill, uint32_t now) {
  uint16_t row[160];
  const int half = 12;                                        // demi-largeur du reflet (px)
  int pos = (int)((now * 120UL / 1000) % (uint32_t)(fill + 4 * half)) - 2 * half;  // ~120 px/s, entre et sort de la zone remplie
  for (int i = 0; i < w; i++) {
    if (i >= fill) { row[i] = 0; continue; }
    int dist = i > pos ? i - pos : pos - i;
    row[i] = dist < half ? mixWhite(brandRgb(i * 1000 / (w - 1)), (half - dist) * 10) : brandAt(i * 1000 / (w - 1));
  }
  d.startWrite();
  d.setAddrWindow(x, y, w, h);
  for (int j = 0; j < h; j++) d.writePixels(row, w);
  d.endWrite();
}

// Logo (assets/branding/logo-mark.svg, viewBox 64x64) : deux lames et l'aiguille centrale en primitives, dans un masque 1 bit
// de 66x61 px (échelle 1,2 : le tracé fait ~60 px de haut). Approximation : triangles + disques + rectangle arrondi.
static const int LOGO_W = 66, LOGO_H = 61;
#define LX(v) ((int)(((v) - 5.0f) * 1.2f + 0.5f))
#define LY(v) ((int)(((v) - 6.5f) * 1.2f + 0.5f))
#define LS(v) ((int)((v) * 1.2f + 0.5f))
static void drawLogoMask(GFXcanvas1& c) {
  c.fillScreen(0);
  for (int side = 0; side < 2; side++) {  // lame gauche puis son miroir (x -> 64 - x)
    auto X = [side](float v) { return LX(side ? 64.0f - v : v); };
    c.fillTriangle(X(19.8f), LY(19.8f), X(14.1f), LY(17.5f), X(8.8f), LY(20.9f), 1);
    c.fillTriangle(X(19.8f), LY(19.8f), X(8.8f), LY(20.9f), X(6.0f), LY(25.5f), 1);
    c.fillTriangle(X(19.8f), LY(19.8f), X(6.0f), LY(25.5f), X(23.6f), LY(52.0f), 1);
    c.fillTriangle(X(19.8f), LY(19.8f), X(23.6f), LY(52.0f), X(25.9f), LY(44.5f), 1);
    c.fillCircle(X(13.5f), LY(21.5f), LS(5.0f), 1);  // arrondi de la pointe haute
  }
  c.fillRoundRect(LX(23), LY(7), LS(18), LS(17), LS(4.5f), 1);                       // tête de l'aiguille
  c.fillTriangle(LX(23), LY(20), LX(41), LY(20), LX(34.8f), LY(45.7f), 1);           // fût
  c.fillTriangle(LX(23), LY(20), LX(34.8f), LY(45.7f), LX(29.2f), LY(45.7f), 1);
  c.fillCircle(LX(32), LY(50.5f), LS(5.6f), 1);                                       // bobine
}

// Position (‰) du pixel (cx, y) du masque sur le dégradé diagonal du SVG (6,12 -> 58,52) ; brandRgb borne hors 0..1000.
static inline int logoT(int cx, int y) {
  int ux = (int)(cx / 1.2f + 5), uy = (int)(y / 1.2f + 6.5f);            // retour aux unités du viewBox
  return ((ux - 6) * 52 + (uy - 12) * 40) * 1000 / 4304;
}

// Colonne `cx` du logo à (ox, oy) : couleur du dégradé, fond noir hors masque.
static void drawLogoColumn(Adafruit_SPITFT& d, GFXcanvas1& c, int cx, int ox, int oy) {
  uint16_t col[LOGO_H];
  for (int y = 0; y < LOGO_H; y++) col[y] = c.getPixel(cx, y) ? brandAt(logoT(cx, y)) : 0;
  d.startWrite();
  d.setAddrWindow(ox + cx, oy, 1, LOGO_H);
  d.writePixels(col, LOGO_H);
  d.endWrite();
}

// Économiseur : logo plein format à (ox, oy), dégradé assombri à `bright` (0..255), une seule fenêtre d'adressage.
// Palette de 64 teintes recalculée à chaque image ; l'appelant n'appelle que si `bright` a changé.
static void drawLogoPulse(Adafruit_SPITFT& d, GFXcanvas1& c, int ox, int oy, int bright) {
  uint16_t pal[64], row[LOGO_W];
  for (int k = 0; k < 64; k++) {
    Rgb p = brandRgb(k * 1000 / 63);
    pal[k] = c565(p.r * bright / 255, p.g * bright / 255, p.b * bright / 255);
  }
  d.startWrite();
  d.setAddrWindow(ox, oy, LOGO_W, LOGO_H);
  for (int y = 0; y < LOGO_H; y++) {
    for (int x = 0; x < LOGO_W; x++) row[x] = c.getPixel(x, y) ? pal[(logoT(x, y) < 0 ? 0 : logoT(x, y) > 1000 ? 1000 : logoT(x, y)) * 63 / 1000] : 0;
    d.writePixels(row, LOGO_W);
  }
  d.endWrite();
}

// Pastille du bandeau de la page Statut : tuile noire de MINI_W x MINI_H à (x, y) avec le logo réduit (~17x16 px, moyenne de
// blocs 4x4 du masque, bords adoucis) dans son dégradé. Noir derrière : le logo se lirait mal sur le dégradé du bandeau.
static const int MINI_W = 20, MINI_H = 18;
static void drawMiniLogo(Adafruit_SPITFT& d, int x, int y) {
  GFXcanvas1* c = new GFXcanvas1(LOGO_W, LOGO_H);
  if (!c || !c->getBuffer()) { delete c; return; }  // tas insuffisant : bandeau sans logo
  drawLogoMask(*c);
  uint16_t t[MINI_W * MINI_H];
  for (int j = 0; j < MINI_H; j++) {
    for (int i = 0; i < MINI_W; i++) {
      int bx = (i - 1) * 4, by = (j - 1) * 4, n = 0;  // marge de 1 px autour du logo
      if (bx >= 0 && by >= 0 && bx < LOGO_W && by < LOGO_H)
        for (int v = 0; v < 4; v++)
          for (int u = 0; u < 4; u++) n += bx + u < LOGO_W && by + v < LOGO_H && c->getPixel(bx + u, by + v);
      int a = n * 255 / 10;
      a = a > 255 ? 255 : a;
      Rgb p = brandRgb(logoT(bx + 2, by + 2));
      t[j * MINI_W + i] = c565(p.r * a / 255, p.g * a / 255, p.b * a / 255);
    }
  }
  delete c;
  d.startWrite();
  d.setAddrWindow(x, y, MINI_W, MINI_H);
  d.writePixels(t, MINI_W * MINI_H);
  d.endWrite();
}
