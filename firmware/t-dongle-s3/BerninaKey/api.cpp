// Contrat HTTP v1 (core/contract.py) : mêmes routes, mêmes codes et même ordre de contrôles que le
// simulateur emulation_key/handlers.py, qui reste la référence de comportement.
#include "app.h"
#include "config.h"
#include <WiFi.h>
#include <Preferences.h>
#include <esp_http_server.h>
#include "mbedtls/sha256.h"
#include "cJSON.h"
#include "ff.h"
#include <esp_ota_ops.h>

static httpd_handle_t srv = nullptr;
static uint8_t buf[4096];  // tampon unique, utilisé seulement sous txTryLock()

static const char* reason(int s) {
  switch (s) {
    case 200: return "200 OK";
    case 201: return "201 Created";
    case 202: return "202 Accepted";
    case 400: return "400 Bad Request";
    case 403: return "403 Forbidden";
    case 404: return "404 Not Found";
    case 405: return "405 Method Not Allowed";
    case 408: return "408 Request Timeout";
    case 409: return "409 Conflict";
    case 411: return "411 Length Required";
    case 413: return "413 Payload Too Large";
    case 415: return "415 Unsupported Media Type";
    case 422: return "422 Unprocessable Entity";
    case 503: return "503 Service Unavailable";
    case 507: return "507 Insufficient Storage";
    default: return "500 Internal Server Error";
  }
}

static void headers(httpd_req_t* r, int status) {
  httpd_resp_set_status(r, reason(status));
  httpd_resp_set_type(r, "application/json");
  httpd_resp_set_hdr(r, "Connection", "close");
}

static esp_err_t sendJson(httpd_req_t* r, int status, const char* body) {
  headers(r, status);
  return httpd_resp_send(r, body, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t err(httpd_req_t* r, int status, const char* code, const char* msg) {
  char b[200];
  snprintf(b, sizeof b, "{\"error\":{\"code\":\"%s\",\"message\":\"%s\"}}", code, msg);
  headers(r, status);
  if (!strcmp(code, "usb_busy") || !strcmp(code, "operation_in_progress")) httpd_resp_set_hdr(r, "Retry-After", "1");
  return httpd_resp_send(r, b, HTTPD_RESP_USE_STRLEN);
}

// --- Protection DNS rebinding / CSRF : Host connu et pas d'Origin ---
static bool hostAllowed(const char* raw) {
  char h[80];
  strlcpy(h, raw, sizeof h);
  if (h[0] != '[') {
    char* colon = strchr(h, ':');
    if (colon) *colon = 0;
  }
  for (char* p = h; *p; p++) *p = tolower((unsigned char)*p);
  char local[72];
  snprintf(local, sizeof local, "%s.local", g.hostname);
  return !strcmp(h, "bernina") || !strcmp(h, "bernina.local") || !strcmp(h, g.hostname) || !strcmp(h, local) ||
         !strcmp(h, WiFi.localIP().toString().c_str()) || (g.apMode && !strcmp(h, WiFi.softAPIP().toString().c_str()));
}

static bool guard(httpd_req_t* r) {
  char host[80];
  // /status est sondé toutes les 5 s par l'app : il ne compte pas comme activité. Toute autre requête réveille
  // la clé ; loop() (≤200 ms) remonte CPU/Wi-Fi, le changement de fréquence n'étant pas fait depuis la tâche httpd.
  // /sleep ne réveille pas non plus (il vient d'endormir la clé) ; toute autre requête lève la veille forcée.
  // /screen* (écran, identification, infos motif) ne compte pas non plus : l'app peut les envoyer sans réveiller la clé.
  if (strncmp(r->uri, "/status", 7) && strncmp(r->uri, "/sleep", 6) && strncmp(r->uri, "/screen", 7)) {
    g.lastActivity = millis();
    g.forceSleep = false;
  }
  if (httpd_req_get_hdr_value_len(r, "Origin") > 0 ||
      httpd_req_get_hdr_value_str(r, "Host", host, sizeof host) != ESP_OK || !hostAllowed(host)) {
    err(r, 403, "forbidden", "Requête refusée.");
    return false;
  }
  return true;
}

// --- Noms : NAME_ANY_RE + noms DOS réservés ---
bool validName(const char* n) {
  const char* dot = strrchr(n, '.');
  if (!dot) return false;
  size_t stem = dot - n;
  if (stem < 1 || stem > 32 || !isalnum((unsigned char)n[0])) return false;
  for (size_t i = 0; i < stem; i++) {
    unsigned char c = n[i];
    if (c > 127 || !(isalnum(c) || c == '_' || c == '-')) return false;
  }
  if (strlen(dot + 1) != 3 || (strcasecmp(dot + 1, "EXP") && strcasecmp(dot + 1, "INF") && strcasecmp(dot + 1, "BMP"))) return false;
  char up[33];
  for (size_t i = 0; i < stem; i++) up[i] = toupper((unsigned char)n[i]);
  up[stem] = 0;
  static const char* reserved[] = {"CON", "PRN", "AUX", "NUL"};
  for (auto rsv : reserved) if (!strcmp(up, rsv)) return false;
  if (stem == 4 && (!strncmp(up, "COM", 3) || !strncmp(up, "LPT", 3)) && up[3] >= '1' && up[3] <= '9') return false;
  return true;
}

static bool queryName(httpd_req_t* r, char* name, size_t n) {
  char q[200];
  return httpd_req_get_url_query_str(r, q, sizeof q) == ESP_OK && httpd_query_key_value(q, "name", name, n) == ESP_OK &&
         validName(name);
}

static void hexOf(const uint8_t* d, char* out) {
  for (int i = 0; i < 32; i++) sprintf(out + 2 * i, "%02x", d[i]);
}

static bool hashFile(const char* path, char out[65]) {
  static FIL f;  // static comme buf (sous txTryLock) : un FIL porte 4 Ko de tampon, trop pour la pile httpd
  if (f_open(&f, path, FA_READ) != FR_OK) return false;
  mbedtls_sha256_context c;
  mbedtls_sha256_init(&c);
  mbedtls_sha256_starts(&c, 0);
  UINT got = 0;
  bool ok = true;
  while ((ok = f_read(&f, buf, sizeof buf, &got) == FR_OK) && got) mbedtls_sha256_update(&c, buf, got);
  uint8_t d[32];
  mbedtls_sha256_finish(&c, d);
  mbedtls_sha256_free(&c);
  f_close(&f);
  hexOf(d, out);
  return ok;
}

// --- GET /status ---
static esp_err_t sendStatus(httpd_req_t* r, bool awake) {
  static char b[1024];  // static : pile httpd de 10 Ko ; requêtes httpd traitées une à la fois
  char rssi[24] = "";
  bool sta = WiFi.status() == WL_CONNECTED;
  if (sta) snprintf(rssi, sizeof rssi, ",\"rssi\":%d", (int)WiFi.RSSI());
  String ip = sta ? WiFi.localIP().toString() : WiFi.softAPIP().toString();
  bool p = sdPresent();
  snprintf(b, sizeof b,
           "{\"api\":%d,\"online\":true,\"mode\":\"%s\",\"network\":\"%s\",\"ip\":\"%s\","
           "\"sd\":{\"present\":%s,\"total\":%llu,\"free\":%llu},\"storage\":\"%s\",\"max_upload\":%u,\"firmware\":\"%s\",\"sleeping\":%s,\"sleep_after_s\":%d,\"screen_on\":%s,\"features\":[\"rename\",\"reboot\",\"sleep\",\"wake\",\"format\",\"reset\",\"ota\",\"download\",\"config\",\"screen\"],\"ota_rollback\":%s%s}",
           API_VERSION, g.uploading || usbIsDetached() ? "uploading" : "usb_msc", sta ? "sta" : "ap", ip.c_str(), p ? "true" : "false",
           p ? sdTotal() : 0ULL, p ? sdFree() : 0ULL, !p ? "none" : storageIsFlash() ? "flash" : "sd", MAX_UPLOAD, FIRMWARE_VERSION, !awake && g.sleeping ? "true" : "false", (int)g.sleepAfterS, screenLevel() > 0 ? "true" : "false", esp_ota_get_last_invalid_partition() ? "true" : "false", rssi);  // ota_rollback : une mise à jour précédente a été annulée
  return sendJson(r, 200, b);
}

static esp_err_t hStatus(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  return sendStatus(r, false);
}

// --- POST /wake : réveil explicite (guard() a déjà mis à jour lastActivity) ; /status ne réveille pas ---
static esp_err_t hWake(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  return sendStatus(r, true);  // loop() remonte CPU/Wi-Fi sous 200 ms : on annonce déjà « réveillée »
}

// --- GET /files ---
static esp_err_t hFiles(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  if (!sdPresent()) return err(r, 503, "sd_unavailable", "Carte SD absente.");
  if (!txTryLock()) return err(r, 409, "operation_in_progress", "Opération en cours.");
  if (!mountShared()) {
    txUnlock();
    return err(r, 500, "internal_error", "Carte SD illisible.");
  }
  // shortcut: SHA-256 recalculé à chaque appel (quelques Mo à lire) ; ajouter un cache si la carte se remplit beaucoup.
  headers(r, 200);
  httpd_resp_send_chunk(r, "{\"files\":[", HTTPD_RESP_USE_STRLEN);
  FF_DIR d;
  FILINFO fi;
  char root[8], path[300], sha[65], item[160];
  bool first = true;
  if (f_opendir(&d, fatPath("", root, sizeof root)) == FR_OK) {
    while (f_readdir(&d, &fi) == FR_OK && fi.fname[0]) {
      if ((fi.fattrib & (AM_DIR | AM_HID)) || !validName(fi.fname)) continue;
      if (!hashFile(fatPath(fi.fname, path, sizeof path), sha)) continue;
      snprintf(item, sizeof item, "%s{\"name\":\"%s\",\"size\":%lu,\"sha256\":\"%s\"}", first ? "" : ",", fi.fname,
               (unsigned long)fi.fsize, sha);
      httpd_resp_send_chunk(r, item, HTTPD_RESP_USE_STRLEN);
      first = false;
    }
    f_closedir(&d);
  }
  httpd_resp_send_chunk(r, "]}", HTTPD_RESP_USE_STRLEN);
  httpd_resp_send_chunk(r, nullptr, 0);
  unmountShared();
  txUnlock();
  return ESP_OK;
}

// --- POST /upload?name=X&overwrite=0|1 ---
static esp_err_t finishUpload(httpd_req_t* r, const char* msg) {
  scheduleReattach();  // différé : les fichiers suivants réutilisent le même détachement
  g.uploading = false;
  g.progress = -1;
  strlcpy(g.lastMsg, msg, sizeof g.lastMsg);
  txUnlock();
  return ESP_OK;
}

// Dernier .EXP reçu avec succès : mémorisé à part (les .INF/.BMP compagnons écrasent lastMsg) pour « PRETE POUR LA MACHINE ».
static void markExp(const char* name) {
  const char* dot = strrchr(name, '.');
  if (!dot || strcasecmp(dot + 1, "EXP")) return;
  strlcpy(g.lastExp, name, sizeof g.lastExp);
  g.expPending = true;
}

static esp_err_t hUpload(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  char name[40], q[200], ow[4] = "0", ctype[64] = "", want[80] = "";
  if (!queryName(r, name, sizeof name)) return err(r, 422, "invalid_name", "Nom de fichier invalide.");
  if (httpd_req_get_url_query_str(r, q, sizeof q) == ESP_OK && httpd_query_key_value(q, "overwrite", ow, sizeof ow) == ESP_OK &&
      strcmp(ow, "0") && strcmp(ow, "1"))
    return err(r, 400, "bad_request", "overwrite doit valoir 0 ou 1.");
  bool overwrite = !strcmp(ow, "1");
  httpd_req_get_hdr_value_str(r, "Content-Type", ctype, sizeof ctype);
  if (char* semi = strchr(ctype, ';')) *semi = 0;
  for (char* p = ctype; *p; p++) *p = tolower((unsigned char)*p);
  if (strcmp(ctype, "application/octet-stream")) return err(r, 415, "unsupported_media_type", "application/octet-stream attendu.");
  if (httpd_req_get_hdr_value_len(r, "Content-Length") == 0) return err(r, 411, "length_required", "Content-Length obligatoire.");
  size_t len = r->content_len;
  httpd_req_get_hdr_value_str(r, "X-Content-SHA256", want, sizeof want);
  bool hexOk = strlen(want) == 64;
  for (char* p = want; *p; p++) {
    *p = tolower((unsigned char)*p);
    if (!isxdigit((unsigned char)*p)) hexOk = false;
  }
  if (!hexOk) return err(r, 400, "bad_request", "X-Content-SHA256 obligatoire (hex 64).");
  if (len > MAX_UPLOAD) return err(r, 413, "payload_too_large", "Fichier trop volumineux.");
  if (!txTryLock()) return err(r, 409, "operation_in_progress", "Opération en cours.");
  if (!sdPresent()) {
    txUnlock();
    return err(r, 503, "sd_unavailable", "Carte SD absente.");
  }
  if (usbBusy()) {
    txUnlock();
    return err(r, 409, "usb_busy", "Clé utilisée par la machine.");
  }
  g.uploading = true;
  g.progress = 0;
  strlcpy(g.current, name, sizeof g.current);
  if (!detachAndMount()) {
    err(r, 500, "internal_error", "Carte SD illisible.");
    return finishUpload(r, "Erreur carte SD");
  }

  char existing[300] = "", path[300], tmp[300], bak[300];
  uint32_t oldSize = 0;
  bool exists = findCi(name, existing, sizeof existing, &oldSize);
  if (exists && !overwrite) {
    err(r, 409, "exists", "Un fichier de ce nom existe déjà.");
    return finishUpload(r, "Deja present");
  }
  // .tmp-NOM coexiste avec l'ancien fichier jusqu'au renommage : il faut `len` d'espace libre, même en remplaçant.
  if (len > sdFree()) {
    err(r, 507, "insufficient_storage", "Espace insuffisant.");
    return finishUpload(r, storageIsFlash() ? "Memoire pleine" : "Carte pleine");
  }

  // Réception en flux vers .tmp-NOM avec SHA-256 au fil de l'eau (pas de PSRAM sur cette carte).
  char tmpName[48];
  snprintf(tmpName, sizeof tmpName, ".tmp-%s", name);
  fatPath(tmpName, tmp, sizeof tmp);
  static FIL f;  // voir hashFile
  if (f_open(&f, tmp, FA_WRITE | FA_CREATE_ALWAYS) != FR_OK) {
    err(r, 500, "internal_error", "Erreur d'écriture sur la carte SD.");
    return finishUpload(r, "Erreur ecriture");
  }
  mbedtls_sha256_context c;
  mbedtls_sha256_init(&c);
  mbedtls_sha256_starts(&c, 0);
  size_t left = len;
  bool ioOk = true;
  int rc = 1;
  while (left > 0) {
    rc = httpd_req_recv(r, (char*)buf, left < sizeof buf ? left : sizeof buf);
    if (rc <= 0) break;
    UINT wrote = 0;
    if (f_write(&f, buf, rc, &wrote) != FR_OK || wrote != (UINT)rc) {
      ioOk = false;
      break;
    }
    mbedtls_sha256_update(&c, buf, rc);
    left -= rc;
    g.progress = (int)(100 * (len - left) / (len ? len : 1));
  }
  uint8_t d[32];
  char got[65];
  mbedtls_sha256_finish(&c, d);
  mbedtls_sha256_free(&c);
  hexOf(d, got);
  ioOk = f_close(&f) == FR_OK && ioOk;  // f_close vide le cache FatFs sur la carte

  if (left > 0 || !ioOk) {
    f_unlink(tmp);
    if (rc == HTTPD_SOCK_ERR_TIMEOUT) err(r, 408, "request_timeout", "Délai de réception dépassé.");
    else if (!ioOk) err(r, 500, "internal_error", "Erreur d'écriture sur la carte SD.");
    finishUpload(r, "Envoi interrompu");
    return rc <= 0 && rc != HTTPD_SOCK_ERR_TIMEOUT ? ESP_FAIL : ESP_OK;  // ESP_FAIL ferme la connexion coupée
  }
  // Vérification : relecture de ce qui est réellement sur la carte.
  char back[65];
  if (strcmp(got, want) || !hashFile(tmp, back) || strcmp(back, want)) {
    f_unlink(tmp);
    err(r, 422, "checksum_mismatch", "Somme de contrôle incorrecte.");
    return finishUpload(r, "Erreur controle");
  }
  char resp[220];
  if (exists && hashFile(fatPath(existing, path, sizeof path), back) && !strcmp(back, want)) {
    f_unlink(tmp);
    snprintf(resp, sizeof resp, "{\"name\":\"%s\",\"size\":%u,\"sha256\":\"%s\",\"unchanged\":true,\"usb_remounted\":false}",
             existing, (unsigned)len, want);
    markExp(name);
    finishUpload(r, "Deja a jour");
    return sendJson(r, 200, resp);
  }
  // Remplacement atomique : l'ancien passe en .bak-, le nouveau prend sa place, puis le .bak- disparaît.
  if (exists) {
    char bakName[310];
    snprintf(bakName, sizeof bakName, ".bak-%s", existing);
    fatPath(bakName, bak, sizeof bak);
    f_unlink(bak);
    if (f_rename(fatPath(existing, path, sizeof path), bak) != FR_OK) {
      f_unlink(tmp);
      err(r, 500, "internal_error", "Erreur d'écriture sur la carte SD.");
      return finishUpload(r, "Erreur ecriture");
    }
  }
  if (f_rename(tmp, fatPath(name, path, sizeof path)) != FR_OK) {
    if (exists) f_rename(bak, fatPath(existing, path, sizeof path));
    f_unlink(tmp);
    err(r, 500, "internal_error", "Erreur d'écriture sur la carte SD.");
    return finishUpload(r, "Erreur ecriture");
  }
  if (exists) f_unlink(bak);
  snprintf(resp, sizeof resp, "{\"name\":\"%s\",\"size\":%u,\"sha256\":\"%s\",\"unchanged\":false,\"usb_remounted\":false}", name,
           (unsigned)len, want);
  char msg[40];
  snprintf(msg, sizeof msg, "Recu %s", name);
  markExp(name);
  finishUpload(r, msg);  // USB rattaché plus tard (loop) : usb_remounted est faux
  return sendJson(r, exists ? 200 : 201, resp);
}

// --- POST /ota?sha256=HEX : image applicative brute écrite en flux dans la partition OTA inactive ---
// La SD et l'USB ne sont pas touchés : la machine continue de voir la carte jusqu'au redémarrage.
static esp_err_t otaFail(httpd_req_t* r, esp_ota_handle_t h, int status, const char* code, const char* msg) {
  if (h) esp_ota_abort(h);
  g.updating = false;
  g.progress = -1;
  txUnlock();
  return err(r, status, code, msg);
}

static esp_err_t hOta(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  char q[200], want[80] = "";
  if (httpd_req_get_hdr_value_len(r, "Content-Length") == 0) return err(r, 411, "length_required", "Content-Length obligatoire.");
  if (httpd_req_get_url_query_str(r, q, sizeof q) != ESP_OK || httpd_query_key_value(q, "sha256", want, sizeof want) != ESP_OK || strlen(want) != 64)
    return err(r, 400, "bad_request", "sha256 obligatoire (hex 64).");
  for (char* p = want; *p; p++) {
    *p = tolower((unsigned char)*p);
    if (!isxdigit((unsigned char)*p)) return err(r, 400, "bad_request", "sha256 obligatoire (hex 64).");
  }
  const esp_partition_t* part = esp_ota_get_next_update_partition(nullptr);
  if (!part) return err(r, 500, "internal_error", "Aucune partition de mise à jour.");
  size_t len = r->content_len;
  if (len == 0 || len > part->size) return err(r, 413, "payload_too_large", "Image trop volumineuse.");
  if (!txTryLock()) return err(r, 409, "operation_in_progress", "Opération en cours.");
  g.updating = true;
  g.progress = 0;
  esp_ota_handle_t h = 0;
  if (esp_ota_begin(part, len, &h) != ESP_OK) return otaFail(r, 0, 500, "internal_error", "Écriture de la mise à jour impossible.");
  mbedtls_sha256_context c;
  mbedtls_sha256_init(&c);
  mbedtls_sha256_starts(&c, 0);
  size_t left = len;
  int rc = 1;
  bool ioOk = true;
  while (left > 0) {
    rc = httpd_req_recv(r, (char*)buf, left < sizeof buf ? left : sizeof buf);  // buf statique : sous txTryLock
    if (rc <= 0) break;
    if (esp_ota_write(h, buf, rc) != ESP_OK) {
      ioOk = false;
      break;
    }
    mbedtls_sha256_update(&c, buf, rc);
    left -= rc;
    g.progress = (int)(100ULL * (len - left) / len);
  }
  uint8_t d[32];
  char got[65];
  mbedtls_sha256_finish(&c, d);
  mbedtls_sha256_free(&c);
  hexOf(d, got);
  if (left > 0 || !ioOk) {
    bool timeout = rc == HTTPD_SOCK_ERR_TIMEOUT;
    if (!ioOk) otaFail(r, h, 500, "internal_error", "Écriture de la mise à jour impossible.");
    else if (timeout) otaFail(r, h, 408, "request_timeout", "Délai de réception dépassé.");
    else otaFail(r, h, 400, "bad_request", "Envoi interrompu.");  // connexion coupée : la réponse ne partira pas
    return rc <= 0 && !timeout ? ESP_FAIL : ESP_OK;
  }
  if (strcmp(got, want)) return otaFail(r, h, 422, "checksum_mismatch", "Somme de contrôle incorrecte.");
  if (esp_ota_end(h) != ESP_OK) return otaFail(r, 0, 422, "invalid_image", "Image applicative invalide.");  // end libère déjà le handle
  if (esp_ota_set_boot_partition(part) != ESP_OK) return otaFail(r, 0, 500, "internal_error", "Activation de la mise à jour impossible.");
  g.rebootAt = true;  // updating reste vrai jusqu'au redémarrage : pas de veille
  txUnlock();
  return sendJson(r, 200, "{\"accepted\":true,\"reboot\":true}");
}

// --- GET /file?name=X : contenu brut (aperçu des fichiers hors catalogue) ---
// Lecture seule en montage partagé comme /files (USB resté attaché : la machine ne perd pas le disque), donc pas
// de garde usbBusy ; au pire une lecture incomplète si la machine écrit au même moment.
static esp_err_t hDownload(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  char name[40], actual[300], path[300];
  if (!queryName(r, name, sizeof name)) return err(r, 422, "invalid_name", "Nom de fichier invalide.");
  if (!sdPresent()) return err(r, 503, "sd_unavailable", "Carte SD absente.");
  if (!txTryLock()) return err(r, 409, "operation_in_progress", "Opération en cours.");
  if (!mountShared()) {
    txUnlock();
    return err(r, 500, "internal_error", "Carte SD illisible.");
  }
  uint32_t size = 0;
  static FIL f;  // static comme buf (sous txTryLock)
  bool found = findCi(name, actual, sizeof actual, &size);
  if (!found || size > MAX_UPLOAD || f_open(&f, fatPath(actual, path, sizeof path), FA_READ) != FR_OK) {
    unmountShared();
    txUnlock();
    return found && size > MAX_UPLOAD ? err(r, 413, "payload_too_large", "Fichier trop volumineux.")
           : found                    ? err(r, 500, "internal_error", "Lecture impossible.")
                                      : err(r, 404, "not_found", "Fichier introuvable.");
  }
  httpd_resp_set_status(r, reason(200));
  httpd_resp_set_type(r, "application/octet-stream");
  httpd_resp_set_hdr(r, "Connection", "close");
  UINT got = 0;
  esp_err_t rc = ESP_OK;
  while (rc == ESP_OK && f_read(&f, buf, sizeof buf, &got) == FR_OK && got) rc = httpd_resp_send_chunk(r, (const char*)buf, got);
  f_close(&f);
  if (rc == ESP_OK) httpd_resp_send_chunk(r, nullptr, 0);
  unmountShared();
  txUnlock();
  return rc;
}

// --- DELETE /file?name=X ---
static esp_err_t hDelete(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  char name[40], actual[300], path[300];
  if (!queryName(r, name, sizeof name)) return err(r, 422, "invalid_name", "Nom de fichier invalide.");
  if (!txTryLock()) return err(r, 409, "operation_in_progress", "Opération en cours.");
  if (!sdPresent()) {
    txUnlock();
    return err(r, 503, "sd_unavailable", "Carte SD absente.");
  }
  if (usbBusy()) {
    txUnlock();
    return err(r, 409, "usb_busy", "Clé utilisée par la machine.");
  }
  if (!detachAndMount()) {
    txUnlock();
    return err(r, 500, "internal_error", "Carte SD illisible.");
  }
  bool found = findCi(name, actual, sizeof actual, nullptr);
  bool ok = found && f_unlink(fatPath(actual, path, sizeof path)) == FR_OK;
  scheduleReattach();
  txUnlock();
  if (!found) return err(r, 404, "not_found", "Fichier introuvable.");
  if (!ok) return err(r, 500, "internal_error", "Erreur d'écriture sur la carte SD.");
  char resp[120];
  snprintf(resp, sizeof resp, "{\"name\":\"%s\",\"deleted\":true}", name);
  return sendJson(r, 200, resp);
}

// --- POST /rename?from=OLD&to=NEW[&overwrite=1] ---
static esp_err_t hRename(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  char q[200], from[40], to[40], ow[4] = "0";
  if (httpd_req_get_url_query_str(r, q, sizeof q) != ESP_OK || httpd_query_key_value(q, "from", from, sizeof from) != ESP_OK ||
      httpd_query_key_value(q, "to", to, sizeof to) != ESP_OK || !validName(from) || !validName(to))
    return err(r, 422, "invalid_name", "Nom de fichier invalide.");
  httpd_query_key_value(q, "overwrite", ow, sizeof ow);
  if (strcmp(ow, "0") && strcmp(ow, "1")) return err(r, 400, "bad_request", "overwrite doit valoir 0 ou 1.");
  bool overwrite = !strcmp(ow, "1");
  if (!txTryLock()) return err(r, 409, "operation_in_progress", "Opération en cours.");
  if (!sdPresent()) {
    txUnlock();
    return err(r, 503, "sd_unavailable", "Carte SD absente.");
  }
  if (usbBusy()) {
    txUnlock();
    return err(r, 409, "usb_busy", "Clé utilisée par la machine.");
  }
  if (!detachAndMount()) {
    txUnlock();
    return err(r, 500, "internal_error", "Carte SD illisible.");
  }
  char actual[300], other[300], pa[300], pb[300], bak[300], bakName[310], sha[65];
  uint32_t size = 0;
  int status = 200;
  const char *ecode = nullptr, *emsg = nullptr;
  if (!findCi(from, actual, sizeof actual, &size)) {
    status = 404, ecode = "not_found", emsg = "Fichier introuvable.";
  } else if (strcmp(actual, to)) {  // identique au caractère près : rien à faire
    bool otherExists = strcasecmp(actual, to) && findCi(to, other, sizeof other, nullptr);
    bool ok = true;
    if (otherExists && !overwrite) {
      status = 409, ecode = "exists", emsg = "Un fichier de ce nom existe déjà.";
    } else if (!strcasecmp(actual, to)) {  // changement de casse seul : FatFs refuse (FR_EXIST), on passe par un nom temporaire
      char tmpName[48], tmp[300];
      snprintf(tmpName, sizeof tmpName, ".tmp-%s", to);
      fatPath(tmpName, tmp, sizeof tmp);
      f_unlink(tmp);
      ok = f_rename(fatPath(actual, pa, sizeof pa), tmp) == FR_OK;
      if (ok && !(ok = f_rename(tmp, fatPath(to, pb, sizeof pb)) == FR_OK)) f_rename(tmp, pa);
    } else if (otherExists) {  // écrasement : la cible passe en .bak- le temps du renommage
      snprintf(bakName, sizeof bakName, ".bak-%s", other);
      fatPath(bakName, bak, sizeof bak);
      f_unlink(bak);
      ok = f_rename(fatPath(other, pb, sizeof pb), bak) == FR_OK;
      if (ok && !(ok = f_rename(fatPath(actual, pa, sizeof pa), fatPath(to, pb, sizeof pb)) == FR_OK)) f_rename(bak, fatPath(other, pb, sizeof pb));
      if (ok) f_unlink(bak);
    } else {
      ok = f_rename(fatPath(actual, pa, sizeof pa), fatPath(to, pb, sizeof pb)) == FR_OK;
    }
    if (!ecode && !ok) status = 500, ecode = "internal_error", emsg = "Erreur d'écriture sur la carte SD.";
  }
  if (!ecode && !hashFile(fatPath(to, pb, sizeof pb), sha)) status = 500, ecode = "internal_error", emsg = "Erreur d'écriture sur la carte SD.";
  if (!ecode) {
    FILINFO fi;
    if (f_stat(pb, &fi) == FR_OK) size = fi.fsize;
  }
  scheduleReattach();
  txUnlock();
  if (ecode) return err(r, status, ecode, emsg);
  char resp[160];
  snprintf(resp, sizeof resp, "{\"name\":\"%s\",\"size\":%u,\"sha256\":\"%s\"}", to, (unsigned)size, sha);
  return sendJson(r, 200, resp);
}

// --- POST /reboot ---
static esp_err_t hReboot(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  if (!txTryLock()) return err(r, 409, "operation_in_progress", "Opération en cours.");
  txUnlock();
  g.rebootAt = true;  // loop() attend 1,5 s pour laisser partir la réponse
  return sendJson(r, 202, "{\"accepted\":true,\"reboot\":true}");
}

// --- POST /format : vide la carte (fichiers motif seulement, pas de reformatage FAT) ---
static esp_err_t hFormat(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  if (!txTryLock()) return err(r, 409, "operation_in_progress", "Opération en cours.");
  if (!sdPresent()) {
    txUnlock();
    return err(r, 503, "sd_unavailable", "Carte SD absente.");
  }
  if (usbBusy()) {
    txUnlock();
    return err(r, 409, "usb_busy", "Clé utilisée par la machine.");
  }
  if (!detachAndMount()) {
    txUnlock();
    return err(r, 500, "internal_error", "Carte SD illisible.");
  }
  int n = wipeMotifs();
  scheduleReattach();
  txUnlock();
  if (n < 0) return err(r, 500, "internal_error", "Erreur d'écriture sur la carte SD.");
  char resp[40];
  snprintf(resp, sizeof resp, "{\"deleted\":%d}", n);
  return sendJson(r, 200, resp);
}

// --- POST /reset : oublie le Wi-Fi (comme l'appui long BOOT) puis redémarre ; les fichiers restent ---
static esp_err_t hReset(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  if (!txTryLock()) return err(r, 409, "operation_in_progress", "Opération en cours.");
  forgetWifi();
  txUnlock();
  g.rebootAt = true;
  return sendJson(r, 202, "{\"accepted\":true,\"reboot\":true}");
}

// --- POST /sleep {"after_s": 15..3600} (corps facultatif) : veille immédiate, délai auto mémorisé en NVS ---
static esp_err_t hSleep(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  if (r->content_len > 256) return err(r, 413, "payload_too_large", "Corps trop volumineux.");
  char body[257];
  size_t n = 0;
  while (n < r->content_len) {
    int rc = httpd_req_recv(r, body + n, r->content_len - n);
    if (rc == HTTPD_SOCK_ERR_TIMEOUT) return err(r, 408, "request_timeout", "Délai de réception dépassé.");
    if (rc <= 0) return ESP_FAIL;
    n += rc;
  }
  body[n] = 0;
  if (n) {
    cJSON* j = cJSON_Parse(body);
    cJSON* a = cJSON_GetObjectItem(j, "after_s");
    bool ok = cJSON_IsObject(j) && cJSON_IsNumber(a) && a->valuedouble == (int)a->valuedouble && a->valueint >= 15 && a->valueint <= 3600;
    int v = ok ? a->valueint : 0;
    cJSON_Delete(j);
    if (!ok) return err(r, 400, "bad_request", "after_s doit être un entier entre 15 et 3600.");
    g.sleepAfterS = v;
    cfg.sleepAfterS = v;  // même réglage que /config (le préréglage devient « custom » si la valeur diffère)
    Preferences prefs;
    prefs.begin("key", false);
    prefs.putUInt("sleep_s", v);
    prefs.end();
  }
  g.forceSleep = true;  // loop() applique (CPU, Wi-Fi, écran) si rien n'empêche la veille (envoi, USB, mode AP)
  char resp[80];
  snprintf(resp, sizeof resp, "{\"accepted\":true,\"sleeping\":true,\"sleep_after_s\":%d}", (int)g.sleepAfterS);
  return sendJson(r, 202, resp);
}

// --- Corps JSON commun à /config, /screen, /screen/info : 415, 411, 413 (> 1536), 408 ---
// Renvoie ESP_OK avec *out non nul ; sinon la réponse d'erreur est déjà envoyée et *out est nul.
static esp_err_t readBody(httpd_req_t* r, const char** out) {
  *out = nullptr;
  char ctype[64] = "";
  httpd_req_get_hdr_value_str(r, "Content-Type", ctype, sizeof ctype);
  for (char* p = ctype; *p; p++) *p = tolower((unsigned char)*p);
  if (!strstr(ctype, "json")) return err(r, 415, "unsupported_media_type", "JSON attendu.");
  if (httpd_req_get_hdr_value_len(r, "Content-Length") == 0) return err(r, 411, "length_required", "Content-Length obligatoire.");
  if (r->content_len > 1536) return err(r, 413, "payload_too_large", "Corps trop volumineux.");
  static char body[1537];  // static : pile httpd ; une requête à la fois
  size_t n = 0;
  while (n < r->content_len) {
    int rc = httpd_req_recv(r, body + n, r->content_len - n);
    if (rc == HTTPD_SOCK_ERR_TIMEOUT) return err(r, 408, "request_timeout", "Délai de réception dépassé.");
    if (rc <= 0) return ESP_FAIL;
    n += rc;
  }
  body[n] = 0;
  *out = body;
  return ESP_OK;
}

// Objet JSON ou nullptr après réponse 400.
static cJSON* parseObject(httpd_req_t* r, const char* body, esp_err_t* e) {
  cJSON* j = cJSON_ParseWithOpts(body, nullptr, true);
  if (cJSON_IsObject(j)) return j;
  cJSON_Delete(j);
  *e = err(r, 400, "bad_request", "JSON invalide.");
  return nullptr;
}

// --- GET /config, POST /config (corps partiel) ---
static esp_err_t sendConfig(httpd_req_t* r) {
  static char b[512];
  configJson(b, sizeof b);
  return sendJson(r, 200, b);
}

static esp_err_t hConfigGet(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  return sendConfig(r);
}

static esp_err_t hConfigPost(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  const char* body;
  esp_err_t e = readBody(r, &body);
  if (!body) return e;
  const char* msg = nullptr;
  int code = configApplyJson(body, &msg);
  if (code == 400) return err(r, 400, "bad_request", msg);
  if (code == 422) return err(r, 422, "invalid_config", msg);
  screenSetBrightness(-1);  // la luminosité temporaire de /screen cède à la config
  return sendConfig(r);
}

// --- POST /screen {on?, brightness?, identify?} : au moins une clé ---
static esp_err_t hScreen(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  const char* body;
  esp_err_t e = readBody(r, &body);
  if (!body) return e;
  cJSON* j = parseObject(r, body, &e);
  if (!j) return e;
  const cJSON *on = nullptr, *br = nullptr, *id = nullptr;
  bool bad = false;
  for (cJSON* c = j->child; c; c = c->next) {
    if (!strcmp(c->string, "on") && cJSON_IsBool(c)) on = c;
    else if (!strcmp(c->string, "identify") && cJSON_IsBool(c)) id = c;
    else if (!strcmp(c->string, "brightness") && cJSON_IsNumber(c)) br = c;
    else bad = true;
  }
  bool badRange = br && (br->valuedouble != floor(br->valuedouble) || br->valuedouble < 0 || br->valuedouble > 100);
  int bv = br ? (int)br->valuedouble : -1;
  bool onV = cJSON_IsTrue(on), idV = cJSON_IsTrue(id), any = on || br || id;
  cJSON_Delete(j);
  if (bad || !any) return err(r, 400, "bad_request", "on, brightness ou identify attendu.");
  if (badRange) return err(r, 422, "invalid_config", "brightness doit être un entier entre 0 et 100.");
  if (on) screenSetOn(onV);
  if (br) screenSetBrightness(bv);
  if (id) screenIdentify(idV);
  char resp[48];
  int lvl = screenLevel();
  snprintf(resp, sizeof resp, "{\"on\":%s,\"brightness\":%d}", lvl > 0 ? "true" : "false", lvl);
  return sendJson(r, 200, resp);
}

// --- POST /screen/info {title, colors[≤8]} : RAM seulement, ni SD ni verrou de transaction ---
// Copie ASCII d'au plus cap-1 caractères ; un caractère non ASCII (UTF-8 multi-octets) devient un seul '?'.
static bool asciiCopy(char* dst, size_t cap, const char* src) {
  size_t n = 0;
  for (const unsigned char* p = (const unsigned char*)src; *p; p++) {
    if (*p >= 0x80 && *p < 0xC0) continue;  // octet de suite UTF-8
    if (n + 1 >= cap) return false;
    dst[n++] = *p >= 32 && *p < 127 ? *p : '?';
  }
  dst[n] = 0;
  return true;
}

static esp_err_t hScreenInfo(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  const char* body;
  esp_err_t e = readBody(r, &body);
  if (!body) return e;
  cJSON* j = parseObject(r, body, &e);
  if (!j) return e;
  const cJSON *title = nullptr, *colors = nullptr;
  bool bad = false;
  for (cJSON* c = j->child; c; c = c->next) {
    if (!strcmp(c->string, "title") && cJSON_IsString(c)) title = c;
    else if (!strcmp(c->string, "colors") && cJSON_IsArray(c)) colors = c;
    else bad = true;
  }
  bad = bad || !title || !colors;
  // Structure (400) de chaque couleur avant toute vérification de plage (422).
  cJSON* it;
  if (!bad) cJSON_ArrayForEach(it, colors) {
    if (!cJSON_IsObject(it)) { bad = true; break; }
    bool rgb = false;
    for (cJSON* f = it->child; f; f = f->next) {
      bool str = !strcmp(f->string, "rgb") || !strcmp(f->string, "brand") || !strcmp(f->string, "ref") || !strcmp(f->string, "name");
      if (str ? !cJSON_IsString(f) : (strcmp(f->string, "length_m") || !cJSON_IsNumber(f))) bad = true;
      if (!strcmp(f->string, "rgb")) rgb = true;
    }
    bad = bad || !rgb;
  }
  if (bad) {
    cJSON_Delete(j);
    return err(r, 400, "bad_request", "title (texte) et colors (liste d'objets rgb/brand/ref/name/length_m) attendus.");
  }
  static ScreenInfo si;
  memset(&si, 0, sizeof si);
  bool ok = cJSON_GetArraySize(colors) <= 8 && asciiCopy(si.title, sizeof si.title, title->valuestring);
  cJSON_ArrayForEach(it, colors) {
    if (!ok) break;
    ScreenColor& c = si.c[si.n++];
    const cJSON* rgb = cJSON_GetObjectItem(it, "rgb");
    const cJSON *brand = cJSON_GetObjectItem(it, "brand"), *ref = cJSON_GetObjectItem(it, "ref"), *name = cJSON_GetObjectItem(it, "name"),
                *len = cJSON_GetObjectItem(it, "length_m");
    const char* h = rgb->valuestring;
    ok = strlen(h) == 7 && h[0] == '#';
    for (int i = 1; ok && i < 7; i++) ok = isxdigit((unsigned char)h[i]);
    if (ok) {
      uint32_t v = strtoul(h + 1, nullptr, 16);
      c.r = v >> 16, c.g = v >> 8, c.b = v;
    }
    ok = ok && (!brand || asciiCopy(c.brand, sizeof c.brand, brand->valuestring)) && (!ref || asciiCopy(c.ref, sizeof c.ref, ref->valuestring)) &&
         (!name || asciiCopy(c.name, sizeof c.name, name->valuestring)) && (!len || (len->valuedouble >= 0 && len->valuedouble <= 9999));
    if (ok && len) c.lengthM = len->valuedouble;
  }
  cJSON_Delete(j);
  if (!ok) return err(r, 422, "invalid_config", "Valeur hors plage (titre 24, 8 couleurs, brand 12, ref 10, name 20, length_m 0..9999, rgb #RRGGBB).");
  screenSetInfo(si);
  char resp[48];
  snprintf(resp, sizeof resp, "{\"accepted\":true,\"colors\":%d}", si.n);
  return sendJson(r, 200, resp);
}

// --- POST /wifi {ssid, password, hostname} ---
static const char* wifiError(const char* ssid, const char* pwd, char* host) {
  size_t s = strlen(ssid), p = strlen(pwd);
  if (s < 1 || s > 32) return "Le nom du réseau (SSID) doit faire de 1 à 32 octets.";
  if (p && (p < 8 || p > 63)) return "Le mot de passe doit faire de 8 à 63 caractères ASCII imprimables (ou être vide).";
  for (const char* c = pwd; *c; c++)
    if (*c < 32 || *c > 126) return "Le mot de passe doit faire de 8 à 63 caractères ASCII imprimables (ou être vide).";
  size_t h = strlen(host);
  if (h > 6 && !strcasecmp(host + h - 6, ".local")) host[h -= 6] = 0;
  bool ok = h >= 1 && h <= 63 && isalnum((unsigned char)host[0]) && isalnum((unsigned char)host[h - 1]);
  for (size_t i = 0; ok && i < h; i++) {
    unsigned char c = host[i];
    ok = c < 128 && (isalnum(c) || c == '-');
    host[i] = tolower(c);
  }
  return ok ? nullptr : "Nom d'hôte invalide (lettres, chiffres et tirets, 63 caractères maximum).";
}

static esp_err_t hWifi(httpd_req_t* r) {
  if (!guard(r)) return ESP_OK;
  char ctype[64] = "";
  httpd_req_get_hdr_value_str(r, "Content-Type", ctype, sizeof ctype);
  for (char* p = ctype; *p; p++) *p = tolower((unsigned char)*p);
  if (!strstr(ctype, "json")) return err(r, 415, "unsupported_media_type", "JSON attendu.");
  if (httpd_req_get_hdr_value_len(r, "Content-Length") == 0) return err(r, 411, "length_required", "Content-Length obligatoire.");
  if (r->content_len > 4096) return err(r, 413, "payload_too_large", "Corps trop volumineux.");
  static char body[4097];
  size_t n = 0;
  while (n < r->content_len) {
    int rc = httpd_req_recv(r, body + n, r->content_len - n);
    if (rc == HTTPD_SOCK_ERR_TIMEOUT) return err(r, 408, "request_timeout", "Délai de réception dépassé.");
    if (rc <= 0) return ESP_FAIL;
    n += rc;
  }
  body[n] = 0;
  const char* msg = nullptr;
  int code = saveWifiJson(body, &msg, false);  // validation d'abord : même ordre que le simulateur
  if (code == 400) return err(r, 400, "bad_request", msg);
  if (code == 422) return err(r, 422, "invalid_wifi", msg);
  if (!txTryLock()) return err(r, 409, "operation_in_progress", "Opération en cours.");
  saveWifiJson(body, &msg);
  txUnlock();
  g.rebootAt = true;
  return sendJson(r, 202, "{\"accepted\":true,\"reboot\":true}");
}

// Partagé par POST /wifi et par le fichier BERNINA.CFG déposé par l'app sur la carte.
int saveWifiJson(const char* body, const char** msg, bool write) {
  cJSON* j = cJSON_Parse(body);
  cJSON* js = cJSON_GetObjectItem(j, "ssid");
  cJSON* jp = cJSON_GetObjectItem(j, "password");
  cJSON* jh = cJSON_GetObjectItem(j, "hostname");
  if (!cJSON_IsString(js) || !cJSON_IsString(jh) || (jp && !cJSON_IsString(jp))) {
    cJSON_Delete(j);
    *msg = "JSON invalide.";
    return 400;
  }
  char ssid[40], pwd[70], host[80];
  bool fits = strlen(js->valuestring) < sizeof ssid && (!jp || strlen(jp->valuestring) < sizeof pwd) && strlen(jh->valuestring) < sizeof host;
  strlcpy(ssid, js->valuestring, sizeof ssid);
  strlcpy(pwd, jp ? jp->valuestring : "", sizeof pwd);
  strlcpy(host, jh->valuestring, sizeof host);
  cJSON_Delete(j);
  *msg = fits ? wifiError(ssid, pwd, host) : "Valeur trop longue.";
  if (*msg) return 422;
  if (!write) return 0;
  Preferences prefs;
  prefs.begin("key", false);
  prefs.putString("ssid", ssid);
  prefs.putString("pass", pwd);  // NVS interne de l'ESP32, jamais renvoyé par l'API
  prefs.putString("host", host);
  prefs.end();
  return 0;
}

// --- 404 / 405 au format du contrat ---
static esp_err_t h404(httpd_req_t* r, httpd_err_code_t) {
  if (!guard(r)) return ESP_OK;
  return err(r, 404, "not_found", "Ressource inconnue.");
}

static esp_err_t h405(httpd_req_t* r, httpd_err_code_t) {
  if (!guard(r)) return ESP_OK;
  const char* u = r->uri;
  const char* allow = !strncmp(u, "/upload", 7) || !strncmp(u, "/ota", 4) || !strncmp(u, "/wifi", 5) || !strncmp(u, "/rename", 7) || !strncmp(u, "/reboot", 7) || !strncmp(u, "/format", 7) || !strncmp(u, "/reset", 6) || !strncmp(u, "/sleep", 6) || !strncmp(u, "/wake", 5) || !strncmp(u, "/screen", 7) ? "POST" : !strncmp(u, "/config", 7) ? "GET, POST" : !strncmp(u, "/file?", 6) || !strcmp(u, "/file") ? "GET, DELETE" : "GET";
  httpd_resp_set_hdr(r, "Allow", allow);
  return err(r, 405, "method_not_allowed", "Méthode non autorisée.");
}

bool apiRunning() { return srv != nullptr; }

void apiBegin() {
  httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
  cfg.stack_size = 10240;
  cfg.max_open_sockets = 4;
  cfg.lru_purge_enable = true;
  cfg.max_uri_handlers = 20;  // 17 routes + marge (défaut 8)
  cfg.recv_wait_timeout = 10;  // blocs OTA : marge sur l'écriture flash
  cfg.send_wait_timeout = 10;
  if (httpd_start(&srv, &cfg) != ESP_OK) return;
  static const httpd_uri_t routes[] = {
      {"/status", HTTP_GET, hStatus, nullptr},
      {"/files", HTTP_GET, hFiles, nullptr},
      {"/upload", HTTP_POST, hUpload, nullptr},
      {"/file", HTTP_DELETE, hDelete, nullptr},
      {"/file", HTTP_GET, hDownload, nullptr},
      {"/wifi", HTTP_POST, hWifi, nullptr},
      {"/rename", HTTP_POST, hRename, nullptr},
      {"/reboot", HTTP_POST, hReboot, nullptr},
      {"/format", HTTP_POST, hFormat, nullptr},
      {"/reset", HTTP_POST, hReset, nullptr},
      {"/sleep", HTTP_POST, hSleep, nullptr},
      {"/wake", HTTP_POST, hWake, nullptr},
      {"/ota", HTTP_POST, hOta, nullptr},
      {"/config", HTTP_GET, hConfigGet, nullptr},
      {"/config", HTTP_POST, hConfigPost, nullptr},
      {"/screen", HTTP_POST, hScreen, nullptr},
      {"/screen/info", HTTP_POST, hScreenInfo, nullptr},
  };
  for (auto& u : routes) httpd_register_uri_handler(srv, &u);
  httpd_register_err_handler(srv, HTTPD_404_NOT_FOUND, h404);
  httpd_register_err_handler(srv, HTTPD_405_METHOD_NOT_ALLOWED, h405);
}
