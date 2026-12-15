// Écran ST7735 0,96" 160×80, bouton BOOT et LED APA102 : pages, états prioritaires, luminosité PWM, veille du panneau,
// animations (logo, barre de progression, coche) et QR codes. Police intégrée CP437 : pas d'accents à l'écran.
#include "app.h"
#include "config.h"
#include "brand.h"
#include <qrcode.h>  // esp_qrcode (Nayuki, inclus dans le cœur esp32 Arduino : aucune bibliothèque à ajouter)
#include <SPI.h>
#include <WiFi.h>
#include <Adafruit_GFX.h>
#include <Adafruit_ST7735.h>

#define DOT "\xFA"  // point médian en CP437
#define PIN_LED_DI 40
#define PIN_LED_CLK 39
static const uint32_t WAKE_MS = 10000, READY_MS = 30000, IDENTIFY_MS = 5000, SHORT_MS = 1000, INFO_FROM_MS = 2000, FORGET_FROM_MS = 4000, FORGET_MS = 10000, INFO_MS = 15000;
static const uint32_t FRAME_MS = 40, SPLASH_REVEAL_MS = 800, SPLASH_MS = 1200, CHECK_MS = 400;  // 40 ms = 25 images/s

static SPIClass spi(FSPI);
static Adafruit_ST7735 tft(&spi, PIN_LCD_CS, PIN_LCD_DC, PIN_LCD_RST);

// --- État de l'écran (écrit par la tâche httpd via les screenSet*, lu par loop) ---
static volatile bool remoteOff = false;        // POST /screen {"on":false}
static volatile int tempBright = -1;           // POST /screen {"brightness"} : temporaire, non persisté
static volatile uint32_t wakeUntil = 0;        // allumé de force (bouton, {"on":true}) même en veille / mode « off »
static volatile uint32_t identifyUntil = 0;
static uint32_t readyUntil = 0, infoUntil = 0;  // infoUntil : écran Info ouvert par appui de 2 s
static bool prevDetached = false, panelAsleep = false;
static int curLevel = -1;
static String shown;                           // dernier contenu affiché : on ne redessine que s'il change
static uint8_t page = 0;
static bool haveInfo = false;
static ScreenInfo info;                        // copie locale de `pending`
static ScreenInfo pending;
static volatile uint32_t infoVer = 0;
static uint32_t seenVer = 0;
static portMUX_TYPE infoMux = portMUX_INITIALIZER_UNLOCKED;
// Bouton
static bool btnRaw = false, btnStable = false, pressWasLit = false, forgotten = false;
static uint32_t btnChangedAt = 0, pressAt = 0;
// Animations (toutes pilotées par millis() depuis screenTick, jamais bloquantes)
static bool splashing = true, checkAnim = false, readyShown = false, barShown = false;
static uint32_t splashAt = 0, checkAt = 0;  // splashAt = 0 : pas encore démarré (démarre au premier tick, après l'init USB)
static int splashCol = 0, checkPrev = 0, barPct = -1, barTxt = -1;
static GFXcanvas1* logoCv = nullptr;
// Économiseur d'écran : logo centré qui « respire » quand la clé est calme, avant l'atténuation (voir saverUpdate)
static const uint32_t SAVER_FRAME_MS = 80, SAVER_CYCLE_MS = 2600, SAVER_NO_DIM_MS = 60000;  // 12,5 images/s max
static bool saver = false, calmView = false;
static int saverBright = -1;
static uint32_t viewAt = 0;  // dernier changement de contenu affiché (compte comme un événement)
static String lastAll;

static bool active(uint32_t until, uint32_t now) { return until && (int32_t)(until - now) > 0; }
static bool transfer() { return g.uploading || g.updating || usbIsDetached(); }

void screenSetInfo(const ScreenInfo& in) {
  portENTER_CRITICAL(&infoMux);
  pending = in;
  infoVer = infoVer + 1;
  portEXIT_CRITICAL(&infoMux);
}
void screenSetOn(bool on) {
  remoteOff = !on;
  wakeUntil = on ? millis() + WAKE_MS : 0;  // allume aussi en veille / mode « off » ; ne compte pas comme activité
  if (!on) identifyUntil = 0;
}
void screenSetBrightness(int pct) { tempBright = pct; }
void screenIdentify(bool on) { identifyUntil = on ? millis() + IDENTIFY_MS : 0; }

// Luminosité voulue (%), hors clignotement d'identification.
int screenLevel() {
  uint32_t now = millis();
  if (active(identifyUntil, now)) return 100;
  bool tr = transfer();
  if (remoteOff && !tr) return 0;
  int base = tempBright >= 0 ? tempBright : cfg.brightness;
  if (tr || active(wakeUntil, now) || active(infoUntil, now)) return base;
  if (cfg.screenMode == SCR_OFF || (cfg.screenMode == SCR_AUTO && g.sleeping)) return 0;
  uint32_t last = max((uint32_t)g.lastActivity, lastUsbIo());
  return cfg.dimAfterS && (int32_t)(now - last) > (int32_t)(cfg.dimAfterS * 1000UL) ? cfg.dimBrightness : base;
}

// --- LED APA102 (bit-bang, ordre BGR, luminosité globale minimale) ---
static void apaByte(uint8_t v) {
  for (int i = 7; i >= 0; i--) {
    digitalWrite(PIN_LED_DI, (v >> i) & 1);
    digitalWrite(PIN_LED_CLK, HIGH);
    digitalWrite(PIN_LED_CLK, LOW);
  }
}
static uint32_t ledKey = 0xFFFFFFFF;
static void ledSet(uint8_t r, uint8_t gr, uint8_t b, uint8_t glob) {
  uint32_t key = (uint32_t)glob << 24 | r << 16 | gr << 8 | b;
  if (key == ledKey) return;
  ledKey = key;
  for (int i = 0; i < 4; i++) apaByte(0x00);
  apaByte(0xE0 | glob);
  apaByte(b);
  apaByte(gr);
  apaByte(r);
  for (int i = 0; i < 4; i++) apaByte(0xFF);
}

static void ledUpdate(uint32_t now) {
  if (active(identifyUntil, now)) {
    if ((now / 500) % 2 == 0) ledSet(255, 255, 255, 2);
    else ledSet(0, 0, 0, 1);
  } else if (cfg.ledMode == LED_OFF || g.sleeping) ledSet(0, 0, 0, 1);
  else if (transfer()) {                           // bleu clignotant (2 Hz) : transfert
    if ((now / 250) % 2 == 0) ledSet(0, 0, 255, 1);
    else ledSet(0, 0, 0, 1);
  }
  else if (!sdPresent()) ledSet(255, 0, 0, 1);     // rouge : erreur (pas de SD)
  else ledSet(0, 255, 0, 1);                       // vert faible : prête
}

// --- Rétroéclairage PWM (actif bas) ---
static void setBacklight(int pct) { ledcWrite(PIN_LCD_BL, 255 - pct * 255 / 100); }

void screenBegin() {
  pinMode(PIN_LED_DI, OUTPUT);
  pinMode(PIN_LED_CLK, OUTPUT);
  digitalWrite(PIN_LED_CLK, LOW);
  ledSet(0, 0, 0, 1);  // éteinte au démarrage dans tous les cas
  ledcAttach(PIN_LCD_BL, 20000, 8);
  setBacklight(0);
  g.lastActivity = millis();
  spi.begin(PIN_LCD_SCLK, -1, PIN_LCD_MOSI, PIN_LCD_CS);
  // Décalage 26/1 et couleurs inversées comme le firmware d'usine LilyGO (esp_lcd_panel_set_gap(1, 26)).
  tft.initR(INITR_MINI160x80_PLUGIN);
  tft.setRotation(3);  // à ajuster (1 ou 3) si le texte est à l'envers par rapport au connecteur USB
  tft.cp437(true);
  tft.fillScreen(ST77XX_BLACK);
  tft.setTextWrap(false);
  curLevel = screenLevel();
  setBacklight(curLevel);
}

static String human(uint64_t b) {
  char s[16];
  if (b >= 1000000000ULL) snprintf(s, sizeof s, "%.1f Go", b / 1e9);
  else snprintf(s, sizeof s, "%.0f Mo", b / 1e6);
  return s;
}

// --- Bouton : anti-rebond 30 ms ; appui court (< 1 s) = réveil ou page suivante ; 2 s relâché avant 4 s = Info 15 s ;
// maintenu : compte à rebours à 4 s, oubli du Wi-Fi à 10 s ---
static int pageCount() { return 2 + (haveInfo ? max(1, (info.n + 2) / 3) : 0); }  // Statut, [Dernier motif, Couleurs…], Réseau
static bool canForget() { return !g.updating && !g.uploading && !usbIsDetached(); }

void buttonPoll() {
  uint32_t now = millis();
  bool raw = digitalRead(PIN_BOOT) == LOW;
  if (raw != btnRaw) {
    btnRaw = raw;
    btnChangedAt = now;
  }
  if (btnRaw != btnStable && now - btnChangedAt >= 30) {
    btnStable = btnRaw;
    if (btnStable) {
      pressAt = now;
      pressWasLit = screenLevel() > 0;
      remoteOff = false;
      wakeUntil = now + WAKE_MS;
    } else {
      uint32_t held = now - pressAt;
      if (forgotten) g.rebootAt = true;  // relâché : sinon GPIO0 bas au redémarrage = mode téléchargement
      else if (held < SHORT_MS && pressWasLit) {
        if (active(infoUntil, now)) infoUntil = 0;  // appui court : ferme l'écran Info
        else page = (page + 1) % pageCount();
      } else if (held >= INFO_FROM_MS && held < FORGET_FROM_MS && canForget()) infoUntil = now + INFO_MS;
    }
  }
  if (btnStable) {
    g.lastActivity = now;
    g.forceSleep = false;
    if (!forgotten && now - pressAt >= FORGET_MS && canForget()) {
      forgetWifi();
      forgotten = true;
    }
  }
}

// --- Contenu ---
struct View {
  bool grad = true;                  // bandeau en dégradé de la marque ; false : couleur sémantique `band` (rouge, vert)
  uint16_t band = ST77XX_GREEN, fg = ST77XX_BLACK;
  String title, l[4];
  int32_t sw[4] = {-1, -1, -1, -1};  // pastille de couleur (RGB565) devant la ligne, -1 = aucune
  int progress = -1;                 // % : barre animée (hors clé de redessin, voir barFrame)
  bool check = false;                // coche animée (« Prête pour la machine »)
  bool logo = false;                 // pastille logo à droite du bandeau (page Statut)
  String qr;                         // texte du QR code : mise en page QR à gauche, texte à droite
};

static void semantic(View& v, uint16_t band, uint16_t fg = ST77XX_BLACK) { v.grad = false, v.band = band, v.fg = fg; }

// Texte du QR de connexion Wi-Fi ; \ ; , : " échappés par un antislash (format ZXing).
static String wifiEsc(const char* s) {
  String o;
  for (; *s; s++) {
    if (strchr("\\;,:\"", *s)) o += '\\';
    o += *s;
  }
  return o;
}
static String wifiQr() { return "WIFI:T:WPA;S:" + wifiEsc(g.apSsid) + ";P:" + wifiEsc(g.apPass) + ";;"; }

static String colorRow(const ScreenColor& c) {
  String head = String(c.brand);
  if (c.ref[0]) head += (head.length() ? " " : "") + String(c.ref);
  if (!head.length()) head = c.name[0] ? c.name : "?";
  String tail;
  if (c.lengthM > 0) {
    char n[16];
    snprintf(n, sizeof n, "%.1f", c.lengthM);
    for (char* p = n; *p; p++) if (*p == '.') *p = ',';
    tail = String(" " DOT " ") + n + " m";
  }
  const int maxChars = (160 - 17 - 2) / 6;
  if ((int)(head.length() + tail.length()) > maxChars) head = head.substring(0, max(0, maxChars - (int)tail.length()));
  return head + tail;
}

static uint16_t rgb565(const ScreenColor& c) { return tft.color565(c.r, c.g, c.b); }

static void motifPage(View& v, int k) {
  int m = max(1, (info.n + 2) / 3), first = k * 3;
  v.title = k == 0 ? String("DERNIER MOTIF") : "COULEURS " + String(k + 1) + "/" + String(m);
  int row = 0;
  if (k == 0) v.l[row++] = info.title[0] ? info.title : "(sans titre)";
  for (int i = first; i < info.n && i < first + 3 && row < 4; i++, row++) {
    v.l[row] = colorRow(info.c[i]);
    v.sw[row] = rgb565(info.c[i]);
  }
}

static void networkPage(View& v, bool sta) {
  static int rssi = 0;
  static uint32_t rssiAt = 0;
  if (!rssiAt || millis() - rssiAt > 2000) {  // RSSI rafraîchi toutes les 2 s : évite un redessin permanent
    rssi = WiFi.RSSI();
    rssiAt = millis();
  }
  v.title = "RESEAU";
  if (sta) {
    v.l[0] = WiFi.SSID();
    v.l[1] = WiFi.localIP().toString();
    v.l[2] = String(g.hostname) + ".local";
    v.l[3] = "Signal " + String(rssi) + " dBm";
  } else if (g.apMode) {
    v.l[0] = String("Wi-Fi ") + g.apSsid;
    v.l[1] = WiFi.softAPIP().toString();
    v.l[2] = String(g.hostname) + ".local";
    v.l[3] = "Pas de reseau";
  } else {
    v.l[0] = "Wi-Fi: connexion...";
  }
}

// Espace libre suivi du stockage actif (« SD » ou « Flash » : mémoire interne, voir storage.cpp).
static String freeLine() { return String("Libre ") + human(sdFree()) + (storageIsFlash() ? " Flash" : " SD"); }

static void statusPage(View& v, bool sta) {
  v.title = "USB PRET";  // 8 car. x 12 px = 96 px : tient avec la pastille logo (x >= 140)
  v.logo = !g.apMode || sta;
  v.l[3] = String("Libre ") + human(sdFree());
  if (g.apMode && !sta) {
    v.title = "CONFIG";  // QR de connexion à gauche, identifiants à droite (86 px : 14 caractères)
    v.qr = wifiQr();
    v.l[0] = g.apSsid;
    v.l[1] = String("Mdp ") + g.apPass;
    v.l[2] = WiFi.softAPIP().toString();
    return;
  }
  // Barres plutôt que dBm (qui varient sans cesse et feraient redessiner l'écran) ; seuils de ui/link.py.
  int rssi = WiFi.RSSI(), bars = rssi >= -55 ? 4 : rssi >= -67 ? 3 : rssi >= -75 ? 2 : 1;
  v.l[0] = sta ? WiFi.SSID() + " " + String("||||").substring(0, bars) : String("Wi-Fi: connexion...");
  v.l[1] = sta ? WiFi.localIP().toString() : String("");
  v.l[2] = String(g.hostname) + ".local";
  v.l[3] = g.lastMsg[0] ? String(g.lastMsg) : freeLine();
}

// Écran Info (appui de 2 s). Pas de QR d'URL : la clé ne sert aucune page à GET / (API JSON seulement).
static void infoPage(View& v, bool sta) {
  v.title = "INFO";
  const char* fw = FIRMWARE_VERSION + sizeof("tdongle-") - 1;  // sans le préfixe « tdongle- »
  if (g.apMode && !sta) {
    v.qr = wifiQr();
    v.l[0] = g.apSsid;
    v.l[1] = String("Mdp ") + g.apPass;
    v.l[2] = WiFi.softAPIP().toString();
    v.l[3] = String("v") + fw + " " + human(sdFree());
  } else {
    v.l[0] = sta ? WiFi.localIP().toString() : String("Wi-Fi: connexion...");
    v.l[1] = String(g.hostname) + ".local";
    v.l[2] = String("Logiciel ") + fw;
    v.l[3] = freeLine();
  }
}

static void buildView(View& v, uint32_t now) {
  calmView = false;
  uint32_t held = btnStable ? now - pressAt : 0;
  bool sta = WiFi.status() == WL_CONNECTED;
  bool progress = g.progress >= 0;
  if (forgotten) {
    semantic(v, ST77XX_RED, ST77XX_WHITE);
    v.title = "WI-FI\nOUBLIE";
    v.l[0] = "Relachez le bouton";
  } else if (held >= FORGET_FROM_MS && canForget()) {
    int left = (FORGET_MS - min(held, FORGET_MS) + 999) / 1000;
    semantic(v, ST77XX_RED, ST77XX_WHITE);
    v.title = "OUBLI DU\nWI-FI";
    v.l[0] = "Relachez pour annuler";
    v.l[1] = String(left) + " s";
  } else if ((held >= INFO_FROM_MS || active(infoUntil, now)) && canForget()) {
    infoPage(v, sta);
  } else if (active(identifyUntil, now)) {
    v.title = "CETTE CLE";
    v.l[0] = String(g.hostname) + ".local";
    v.l[1] = sta ? WiFi.localIP().toString() : WiFi.softAPIP().toString();
  } else if (g.updating) {
    v.title = "MISE A JOUR";
    v.l[0] = "Ne pas debrancher";
    v.progress = progress ? g.progress : 0;
  } else if (!sdPresent()) {
    semantic(v, ST77XX_RED);
    v.title = "PAS DE SD";
    v.l[0] = "Carte FAT32 (MBR)";
    v.l[1] = "puis rebrancher";
  } else if (g.uploading || usbIsDetached()) {
    semantic(v, ST77XX_RED, ST77XX_WHITE);
    v.title = "NE PAS\nRETIRER";
    v.l[0] = g.uploading ? String(g.current) : String("Finalisation...");
    v.progress = g.uploading ? (progress ? g.progress : 0) : -1;
  } else if (active(readyUntil, now)) {
    semantic(v, ST77XX_GREEN);
    v.check = true;
    v.title = "PRETE POUR\nLA MACHINE";
    v.l[0] = g.lastExp;
    v.l[1] = freeLine();
  } else {
    calmView = !(g.apMode && !sta);  // pages normales : l'économiseur peut passer (pas sur le QR de configuration)
    int total = pageCount();
    if (page >= total) page = 0;
    if (page == 0) statusPage(v, sta);
    else if (page == total - 1) networkPage(v, sta);
    else motifPage(v, page - 1);
  }
}

// --- QR code (esp_qrcode : version <= 3, ECC bas, modules de 2 px, zone calme de 2 modules) ---
static void qrPaint(esp_qrcode_handle_t q) {
  const int px = 2, quiet = 2, n = esp_qrcode_get_size(q), side = (n + 2 * quiet) * px, x0 = 2, y0 = (80 - side) / 2;
  tft.fillRect(x0, y0, side, side, ST77XX_WHITE);
  for (int y = 0; y < n; y++) {
    for (int x = 0; x < n;) {
      if (!esp_qrcode_get_module(q, x, y)) { x++; continue; }
      int run = 1;
      while (x + run < n && esp_qrcode_get_module(q, x + run, y)) run++;  // une seule fillRect par suite de modules noirs
      tft.fillRect(x0 + (quiet + x) * px, y0 + (quiet + y) * px, run * px, px, ST77XX_BLACK);
      x += run;
    }
  }
}

// --- Coche animée : deux traits (A->B puis B->C) tracés progressivement, t de 0 à 1000 ---
static const int CHK[3][2] = {{127, 64}, {136, 73}, {153, 52}}, CHK_CORNER = 320;  // 320 ‰ du tracé pour le 1er trait
static void checkPt(int t, int& x, int& y) {
  int a = t < CHK_CORNER ? 0 : 1, k = a ? (t - CHK_CORNER) * 1000 / (1000 - CHK_CORNER) : t * 1000 / CHK_CORNER;
  x = CHK[a][0] + (CHK[a + 1][0] - CHK[a][0]) * k / 1000;
  y = CHK[a][1] + (CHK[a + 1][1] - CHK[a][1]) * k / 1000;
}
static void checkTo(int t) {  // trace de checkPrev à t (épaisseur 3 px)
  if (checkPrev < CHK_CORNER && t > CHK_CORNER) {
    int mid = t;
    t = CHK_CORNER;
    int x0, y0, x1, y1;
    checkPt(checkPrev, x0, y0), checkPt(t, x1, y1);
    for (int d = 0; d < 3; d++) tft.drawLine(x0 + (d & 1), y0 + (d >> 1), x1 + (d & 1), y1 + (d >> 1), ST77XX_GREEN);
    checkPrev = t, t = mid;
  }
  int x0, y0, x1, y1;
  checkPt(checkPrev, x0, y0), checkPt(t, x1, y1);
  for (int d = 0; d < 3; d++) tft.drawLine(x0 + (d & 1), y0 + (d >> 1), x1 + (d & 1), y1 + (d >> 1), ST77XX_GREEN);
  checkPrev = t;
}

// --- Barre de progression : le pourcentage (taille 2) ne se redessine que s'il change, la barre à chaque image ---
static void barFrame(uint32_t now) {
  int p = constrain(barPct, 0, 100);
  if (p != barTxt) {
    barTxt = p;
    tft.fillRect(3, 52, 80, 16, ST77XX_BLACK);
    tft.setTextSize(2);
    tft.setTextColor(ST77XX_WHITE);
    tft.setCursor(3, 52);
    tft.print(String(p) + " %");
  }
  brandBar(tft, 4, 71, 152, 6, 152 * p / 100, now);
}

static void draw(const View& v) {
  int lines = 1;
  for (char ch : v.title) if (ch == '\n') lines++;
  int bandH = 2 + 16 * lines, left = v.qr.length() ? 74 : 0;  // mise en page QR : texte à droite de x = 74
  tft.fillScreen(ST77XX_BLACK);
  if (v.grad) fillBrandRect(tft, left, 0, 160 - left, bandH);
  else tft.fillRect(left, 0, 160 - left, bandH, v.band);
  tft.setTextColor(v.fg);
  tft.setTextSize(2);
  int from = 0, y = 2;
  while (from <= (int)v.title.length()) {
    int nl = v.title.indexOf('\n', from);
    tft.setCursor(left + 3, y);
    tft.print(v.title.substring(from, nl < 0 ? v.title.length() : nl));
    if (nl < 0) break;
    from = nl + 1;
    y += 16;
  }
  if (v.logo) drawMiniLogo(tft, 160 - MINI_W, 0);
  tft.setTextSize(1);
  tft.setTextColor(ST77XX_WHITE);
  int y0 = bandH + 5, step = lines > 1 ? 12 : 14;
  for (int i = 0; i < 4; i++) {
    int ry = y0 + i * step, x = left + 3;
    if (v.sw[i] >= 0) {
      tft.drawRect(3, ry - 1, 10, 10, ST77XX_WHITE);
      tft.fillRect(4, ry, 8, 8, (uint16_t)v.sw[i]);
      x = 17;
    }
    tft.setCursor(x, ry);
    tft.print(v.l[i]);
  }
  if (left) {
    esp_qrcode_config_t qc = {qrPaint, 3, ESP_QRCODE_ECC_LOW};  // échec (texte trop long) : zone laissée noire, texte seul
    esp_qrcode_generate(&qc, v.qr.c_str());
  }
  barShown = v.progress >= 0;
  if (barShown) {
    tft.drawRect(3, 70, 154, 8, ST77XX_WHITE);
    barTxt = -1;
    barFrame(millis());
  }
  if (!v.check) readyShown = false;
  else {  // première apparition : coche animée ; redessin de la même vue (réveil, texte) : coche complète d'emblée
    checkPrev = 0;
    if (!readyShown) checkAnim = true, checkAt = millis();
    else checkTo(1000);
    readyShown = true;
  }
}

// --- Animations : appelée toutes les ~20 ms (loop, attente Wi-Fi) ; une image toutes les FRAME_MS, rien d'autre à faire ---
static void stopAnims() {  // écran éteint, atténué ou en veille : plus d'animation
  splashing = checkAnim = false;
  delete logoCv;
  logoCv = nullptr;
}

void screenTick() {
  static uint32_t last = 0;
  uint32_t now = millis();
  if (now - last < FRAME_MS) return;
  last = now;
  // Pas d'animation panneau éteint, en veille, ni atténué (luminosité sous la consigne) : économie et chauffe.
  bool dimmed = curLevel < (tempBright >= 0 ? tempBright : cfg.brightness);
  if (panelAsleep || curLevel <= 0 || g.sleeping || dimmed) {
    if (curLevel <= 0 || panelAsleep || g.sleeping) stopAnims();
    return;
  }
  if (splashing) {
    const int ox = (160 - LOGO_W) / 2, oy = (80 - LOGO_H) / 2;
    if (!splashAt) {  // premier tick = après l'init USB MSC : le temps de la SD n'entame pas la durée du logo
      splashAt = now;
      logoCv = new GFXcanvas1(LOGO_W, LOGO_H);
      if (!logoCv || !logoCv->getBuffer()) return stopAnims();
      drawLogoMask(*logoCv);
      tft.fillScreen(ST77XX_BLACK);
    }
    int target = (int)min(now - splashAt, SPLASH_REVEAL_MS) * LOGO_W / SPLASH_REVEAL_MS;  // balayage gauche -> droite
    for (; splashCol < target; splashCol++) drawLogoColumn(tft, *logoCv, splashCol, ox, oy);
    if (now - splashAt >= SPLASH_MS) {
      stopAnims();
      tft.fillScreen(ST77XX_BLACK);
      shown = "";  // la vue normale se dessine au prochain screenUpdate
    }
    return;
  }
  if (saver) {  // respiration : luminosité 35..100 %, redessin seulement si le palier change
    static uint32_t saverAt = 0;
    if (now - saverAt < SAVER_FRAME_MS) return;
    saverAt = now;
    if (!logoCv) {
      logoCv = new GFXcanvas1(LOGO_W, LOGO_H);
      if (!logoCv || !logoCv->getBuffer()) { delete logoCv; logoCv = nullptr; return; }
      drawLogoMask(*logoCv);
    }
    int b = 90 + (int)(165 * (1 + sinf(6.2831853f * (now % SAVER_CYCLE_MS) / SAVER_CYCLE_MS)) / 2) / 8 * 8;
    if (b != saverBright) {
      saverBright = b;
      drawLogoPulse(tft, *logoCv, (160 - LOGO_W) / 2, (80 - LOGO_H) / 2, b);
    }
    return;
  }
  if (checkAnim) {
    int t = (int)min(now - checkAt, CHECK_MS) * 1000 / CHECK_MS;
    checkTo(t);
    if (t >= 1000) checkAnim = false;
  }
  if (barShown) barFrame(now);
}

// Économiseur : actif quand la vue est calme (pages normales, pas de transfert) et que rien ne s'est passé (requête HTTP,
// bouton, accès USB de la machine, changement d'affichage) depuis `from` ; s'arrête dès qu'un événement survient ou que
// l'écran s'atténue / s'éteint (lvl < luminosité normale). `from` = moitié du délai d'atténuation, donc toujours avant
// elle ; sans atténuation (dim_after_s = 0), 60 s d'inactivité, jusqu'à la veille de l'écran s'il y en a une.
static bool saverWanted(uint32_t now, int lvl) {
  int base = tempBright >= 0 ? tempBright : cfg.brightness;
  uint32_t last = max(max((uint32_t)g.lastActivity, lastUsbIo()), viewAt);
  uint32_t from = cfg.dimAfterS ? cfg.dimAfterS * 500UL : SAVER_NO_DIM_MS;
  return calmView && !splashing && !btnStable && lvl >= base && now - last >= from;
}

void screenUpdate() {
  uint32_t now = millis();
  // « Prête pour la machine » : 30 s après la réattache USB qui suit la réception d'un .EXP.
  bool det = usbIsDetached();
  if (det || g.uploading) readyUntil = 0;
  if (prevDetached && !det && g.expPending) {
    g.expPending = false;
    readyUntil = now + READY_MS;
  }
  prevDetached = det;
  if (remoteOff && transfer()) remoteOff = false;  // un transfert rallume l'écran
  if (infoVer != seenVer) {
    portENTER_CRITICAL(&infoMux);
    info = pending;
    seenVer = infoVer;
    portEXIT_CRITICAL(&infoMux);
    haveInfo = true;
  }
  ledUpdate(now);

  bool ident = active(identifyUntil, now);
  int lvl = ident ? ((now / 500) % 2 == 0 ? 100 : 0) : screenLevel();
  if (lvl == 0 && !ident) {
    if (curLevel != 0) {
      setBacklight(0);
      curLevel = 0;
    }
    stopAnims();
    saver = false;
    if (!panelAsleep) {  // DISPOFF puis SLPIN ; la mémoire d'image est conservée
      tft.enableDisplay(false);
      tft.enableSleep(true);
      panelAsleep = true;
    }
    return;  // pas de redessin écran éteint
  }
  if (panelAsleep) {  // réveil : SLPOUT (120 ms), DISPON, redessin forcé avant de rallumer
    tft.enableSleep(false);
    delay(120);
    tft.enableDisplay(true);
    panelAsleep = false;
    shown = "";
  }
  if (!splashing) {  // le logo de démarrage reste affiché tant qu'il joue
    View v;
    buildView(v, now);
    barPct = v.progress;  // la barre n'est pas dans la clé : elle se redessine seule (barFrame)
    String all = v.title + "|" + v.l[0] + "|" + v.l[1] + "|" + v.l[2] + "|" + v.l[3] + "|" + v.grad + "|" + v.band + "|" + v.fg + "|" +
                 (v.progress >= 0) + "|" + v.check + "|" + v.qr + "|" + v.sw[0] + "|" + v.sw[1] + "|" + v.sw[2] + "|" + v.sw[3];
    if (all != lastAll) lastAll = all, viewAt = now;
    bool want = saverWanted(now, lvl);
    if (want && !saver) {  // entrée : écran noir, le logo est dessiné par screenTick
      saver = true;
      saverBright = -1;
      tft.fillScreen(ST77XX_BLACK);
    } else if (!want && saver) {  // sortie immédiate : redessin de la vue normale
      saver = false;
      shown = "";
    }
    if (!saver && all != shown) {
      shown = all;
      draw(v);
    }
  }
  if (lvl != curLevel) {
    setBacklight(lvl);
    curLevel = lvl;
  }
}
