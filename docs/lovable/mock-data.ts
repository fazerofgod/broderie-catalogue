// Données fictives pour le prototype Broderie Catalogue. Aucune donnée personnelle réelle.
// Titres en français (clés de contenu, pas d'UI) : l'UI passe par useT().

export type Fmt = "exp" | "jef" | "pes" | "dst" | "vp3" | "hus" | "vip" | "xxx" | "pcs";

export interface Tag { id: number; name: string; color?: string | null; count: number; familyId?: number | null; auto?: boolean; confirmed?: boolean }
export interface ThreadColor { idx: number; rgb: string; name?: string; brand?: string; ref?: string; origin: "manual" | "inf" | "edr" | "col" | "vp3" | "pes" | "jef" | "hus" | "default"; stitches?: number }
export interface Pattern { id: number; title: string; format: Fmt; formats: Fmt[]; favorite: boolean; notes: string; stitchCount?: number; colorChanges?: number; colorCount?: number; widthMm?: number; heightMm?: number; fileSize?: number; infStatus?: "ok" | "partial" | "invalid"; tags: Tag[]; colors: ThreadColor[]; sizeLabels: string[]; nSizes: number; quarterTurns: 0 | 1 | 2 | 3; hasExp: boolean; alerts: { kind: string; text: string }[]; createdAt: string; folder: string }
export interface Spool { id: string; brand: string; ref: string; name: string; rgb: string; note: string; favorite: boolean; qty: number; lengthM?: number; usedM: number }
export interface Collection { id: number; name: string; kind: "collection" | "projet"; count: number }
export interface SendRecord { id: number; patternId?: number; title: string; remoteName: string; simulated: boolean; startedAt: string; finishedAt?: string; status: "running" | "ok" | "failed" | "cancelled" | "unknown"; error?: string }
export interface QueueItem { patternId: number; title: string; progress: number; status: "pending" | "sending" | "cancelled" }
export interface EmbroideryEntry { id: number; patternId?: number; title: string; embroideredAt: string; fabric: string; hoop: string; notes: string }
export interface KeyStatus { kind: "unconfigured" | "unknown" | "online" | "busy" | "offline"; simulated: boolean; mode: "usb_msc" | "uploading"; ip?: string; firmware: string; sd: { present: boolean; totalMb: number; freeMb: number }; rssi?: number; sleeping?: boolean; screenOn?: boolean; otaAvailable?: boolean; deviceScreen: "ready" | "do_not_remove" | "no_sd" | "updating" | "identify" | "idle" }
export interface KeyConfig { preset: "reactive" | "balanced" | "cool" | "custom"; sleepAfterS: number; brightness: number; dimAfterS: number; screenMode: "auto" | "always_on" | "off"; cpuActiveMhz: 160 | 240; txPowerDbm: number }
export interface Settings { theme_mode: "auto" | "jour" | "nuit"; ui_language: "auto" | "fr" | "en"; ui_density: "compact" | "comfortable"; reduce_animations: boolean; grid_zoom: number; sidebar_order: string[]; dongle_mode: "simulation" | "reseau"; onboarding_done: boolean; autotag_enabled: boolean }
export interface Library { id: string; name: string; color: "bleu" | "violet" | "vert" | "orange" | "rose" | "gris"; patternCount: number }

// ---------- Tags ----------
export const tags: Tag[] = [
  { id: 1, name: "Fleurs", color: "#e0457b", count: 4, familyId: 10, confirmed: true },
  { id: 2, name: "Lettres", color: "#3b82f6", count: 3, familyId: 11, confirmed: true },
  { id: 3, name: "Noël", color: "#16a34a", count: 2, familyId: 12, confirmed: true },
  { id: 4, name: "Animaux", color: "#ea7a12", count: 2, familyId: 10, confirmed: true },
  { id: 5, name: "Bordure", color: null, count: 2, auto: true, confirmed: false }, // auto-tag à valider (pointillé)
  { id: 6, name: "Enfant", color: "#8b5cf6", count: 2, auto: true, confirmed: false },
];
const t = (...ids: number[]) => tags.filter((x) => ids.includes(x.id));

// ---------- Motifs (12) ----------
const c = (idx: number, rgb: string, name: string, brand: string, ref: string, origin: ThreadColor["origin"], stitches: number): ThreadColor =>
  ({ idx, rgb, name, brand, ref, origin, stitches });

export const patterns: Pattern[] = [
  { id: 1, title: "Rose ancienne", format: "exp", formats: ["exp", "pes", "jef"], favorite: true, notes: "Brodée sur lin, stabilisateur déchirable.", stitchCount: 18420, colorChanges: 5, colorCount: 6, widthMm: 82, heightMm: 60, fileSize: 74_200, infStatus: "ok", tags: t(1), colors: [c(1, "#b42f4a", "Rouge rubis", "Madeira", "1147", "inf", 6200), c(2, "#e58aa0", "Rose tendre", "Madeira", "1115", "inf", 3900), c(3, "#2f6b3a", "Vert mousse", "Madeira", "1051", "inf", 4100), c(4, "#f4e9c8", "Crème", "Madeira", "1001", "inf", 1800), c(5, "#7a4a2b", "Brun", "Madeira", "1149", "inf", 1500), c(6, "#f7f7f7", "Blanc", "Madeira", "1000", "inf", 920)], sizeLabels: [], nSizes: 1, quarterTurns: 0, hasExp: true, alerts: [], createdAt: "2026-10-02T09:12:00", folder: "Fleurs" },
  { id: 2, title: "Monogramme A", format: "exp", formats: ["exp"], favorite: true, notes: "", stitchCount: 9200, colorChanges: 0, colorCount: 1, widthMm: 50, heightMm: 50, fileSize: 41_800, infStatus: "ok", tags: t(2), colors: [c(1, "#1f3a5f", "Bleu marine", "Isacord", "3544", "manual", 9200)], sizeLabels: ["4X4"], nSizes: 1, quarterTurns: 0, hasExp: true, alerts: [], createdAt: "2026-10-05T14:30:00", folder: "Lettres" },
  { id: 3, title: "Sapin de Noël", format: "jef", formats: ["jef", "pes"], favorite: false, notes: "Convertir avant envoi.", stitchCount: 12650, colorChanges: 3, colorCount: 4, widthMm: 95, heightMm: 120, fileSize: 52_300, tags: t(3), colors: [c(1, "#1d5a2d", "Vert sapin", "Isacord", "5374", "jef", 7400), c(2, "#c2a14a", "Or", "Isacord", "0822", "jef", 2200), c(3, "#b3262d", "Rouge", "Isacord", "1805", "jef", 1900), c(4, "#6b4226", "Brun", "Isacord", "0763", "jef", 1150)], sizeLabels: [], nSizes: 1, quarterTurns: 0, hasExp: false, alerts: [], createdAt: "2026-11-01T10:00:00", folder: "Noël" },
  { id: 4, title: "Renard endormi", format: "pes", formats: ["pes"], favorite: false, notes: "", stitchCount: 21300, colorChanges: 6, colorCount: 7, widthMm: 100, heightMm: 70, fileSize: 88_900, tags: t(4, 6), colors: [c(1, "#d9732a", "Orange", "Gunold", "61142", "pes", 9800), c(2, "#f2e6d0", "Crème", "Gunold", "61011", "pes", 4300), c(3, "#3a3a3d", "Anthracite", "Gunold", "61186", "pes", 2100), c(4, "#8a5a3a", "Noisette", "Gunold", "61143", "pes", 5100)], sizeLabels: [], nSizes: 1, quarterTurns: 1, hasExp: false, alerts: [], createdAt: "2026-11-03T16:45:00", folder: "Animaux" },
  { id: 5, title: "Bordure feuilles", format: "dst", formats: ["dst", "exp"], favorite: false, notes: "Répéter 3 fois.", stitchCount: 7800, colorChanges: 1, colorCount: 2, widthMm: 150, heightMm: 30, fileSize: 31_500, tags: t(1, 5), colors: [c(1, "#3d7a45", "Vert prairie", "Madeira", "1250", "default", 5200), c(2, "#a7c957", "Vert anis", "Madeira", "1048", "default", 2600)], sizeLabels: [], nSizes: 1, quarterTurns: 0, hasExp: true, alerts: [], createdAt: "2026-09-18T08:20:00", folder: "Bordures" },
  // Famille : 3 tailles du même motif
  { id: 6, title: "Hibou rond", format: "exp", formats: ["exp", "vp3"], favorite: true, notes: "Famille 3 tailles : 4X4, 6X10, 8X12.", stitchCount: 14100, colorChanges: 4, colorCount: 5, widthMm: 100, heightMm: 100, fileSize: 59_000, infStatus: "partial", tags: t(4, 6), colors: [c(1, "#7a5230", "Brun", "Madeira", "1149", "vp3", 6200), c(2, "#e9c46a", "Jaune", "Madeira", "1023", "vp3", 2400), c(3, "#f7f7f7", "Blanc", "Madeira", "1000", "vp3", 2100)], sizeLabels: ["4X4", "6X10", "8X12"], nSizes: 3, quarterTurns: 0, hasExp: true, alerts: [], createdAt: "2026-10-20T11:11:00", folder: "Animaux" },
  // Motif avec alertes
  { id: 7, title: "Grand cygne", format: "exp", formats: ["exp"], favorite: false, notes: "Ne tient pas dans le cadre 130×180.", stitchCount: 48800, colorChanges: 9, colorCount: 10, widthMm: 210, heightMm: 190, fileSize: 196_000, infStatus: "invalid", tags: [], colors: [c(1, "#f7f7f7", "Blanc", "Isacord", "0010", "default", 30100), c(2, "#e8b44a", "Jaune", "Isacord", "0600", "default", 800)], sizeLabels: [], nSizes: 1, quarterTurns: 0, hasExp: true, alerts: [{ kind: "hors_cadre", text: "Motif plus grand que tous les cadres du profil." }, { kind: "inf_invalide", text: "Fichier INF illisible : couleurs approximatives." }], createdAt: "2026-08-30T19:05:00", folder: "Grands formats" },
  { id: 8, title: "Alphabet cursif B", format: "vp3", formats: ["vp3"], favorite: false, notes: "", stitchCount: 6400, colorChanges: 0, colorCount: 1, widthMm: 40, heightMm: 55, fileSize: 28_400, tags: t(2), colors: [c(1, "#8b1d41", "Bordeaux", "Gunold", "61239", "vp3", 6400)], sizeLabels: [], nSizes: 1, quarterTurns: 0, hasExp: false, alerts: [], createdAt: "2026-09-02T13:00:00", folder: "Lettres" },
  { id: 9, title: "Étoile filante", format: "hus", formats: ["hus", "exp"], favorite: false, notes: "", stitchCount: 5200, colorChanges: 1, colorCount: 2, widthMm: 60, heightMm: 60, fileSize: 22_100, infStatus: "ok", tags: t(3, 6), colors: [c(1, "#f2c94c", "Jaune", "Isacord", "0800", "inf", 3600), c(2, "#c0c4cc", "Argent", "Isacord", "0142", "inf", 1600)], sizeLabels: [], nSizes: 1, quarterTurns: 3, hasExp: true, alerts: [], createdAt: "2026-11-12T09:40:00", folder: "Noël" },
  { id: 10, title: "Pivoine", format: "pcs", formats: ["pcs"], favorite: true, notes: "Fichier ancien, aperçu indisponible.", stitchCount: 16000, colorChanges: 4, colorCount: 5, widthMm: 88, heightMm: 88, fileSize: 64_000, tags: t(1), colors: [c(1, "#d6477a", "Rose vif", "Madeira", "1110", "default", 7000)], sizeLabels: [], nSizes: 1, quarterTurns: 0, hasExp: false, alerts: [], createdAt: "2026-07-14T17:25:00", folder: "Fleurs" },
  { id: 11, title: "Monogramme C cadre", format: "xxx", formats: ["xxx", "exp"], favorite: false, notes: "", stitchCount: 10200, colorChanges: 1, colorCount: 2, widthMm: 70, heightMm: 70, fileSize: 43_000, tags: t(2), colors: [c(1, "#1f3a5f", "Bleu marine", "Isacord", "3544", "manual", 8000), c(2, "#c2a14a", "Or", "Isacord", "0822", "manual", 2200)], sizeLabels: ["6X10"], nSizes: 1, quarterTurns: 2, hasExp: true, alerts: [], createdAt: "2026-10-28T12:00:00", folder: "Lettres" },
  { id: 12, title: "Lapin printemps", format: "vip", formats: ["vip"], favorite: false, notes: "", stitchCount: 11300, colorChanges: 3, colorCount: 4, widthMm: 76, heightMm: 90, fileSize: 47_700, tags: t(4), colors: [c(1, "#e9dcc9", "Écru", "Madeira", "1002", "default", 6000)], sizeLabels: [], nSizes: 1, quarterTurns: 0, hasExp: false, alerts: [], createdAt: "2026-11-20T15:15:00", folder: "Animaux" },
];

// ---------- Bobines (10) ----------
export const spools: Spool[] = [
  { id: "mad-1000", brand: "Madeira", ref: "1000", name: "Blanc", rgb: "#f7f7f7", note: "", favorite: true, qty: 3, lengthM: 1000, usedM: 640 },
  { id: "mad-1147", brand: "Madeira", ref: "1147", name: "Rouge rubis", rgb: "#b42f4a", note: "Cône 5000 m", favorite: false, qty: 1, lengthM: 5000, usedM: 1250 },
  { id: "mad-1051", brand: "Madeira", ref: "1051", name: "Vert mousse", rgb: "#2f6b3a", note: "", favorite: false, qty: 2, lengthM: 1000, usedM: 300 },
  { id: "mad-1149", brand: "Madeira", ref: "1149", name: "Brun", rgb: "#7a4a2b", note: "", favorite: false, qty: 1, lengthM: 1000, usedM: 980 }, // presque épuisée
  { id: "isa-3544", brand: "Isacord", ref: "3544", name: "Bleu marine", rgb: "#1f3a5f", note: "Pour monogrammes", favorite: true, qty: 2, lengthM: 1000, usedM: 410 },
  { id: "isa-0822", brand: "Isacord", ref: "0822", name: "Or", rgb: "#c2a14a", note: "", favorite: false, qty: 1, lengthM: 1000, usedM: 150 },
  { id: "isa-1805", brand: "Isacord", ref: "1805", name: "Rouge", rgb: "#b3262d", note: "", favorite: false, qty: 0, lengthM: 1000, usedM: 0 }, // à acheter
  { id: "isa-0010", brand: "Isacord", ref: "0010", name: "Blanc", rgb: "#f7f7f7", note: "", favorite: false, qty: 2, usedM: 520 }, // longueur inconnue
  { id: "gun-61142", brand: "Gunold", ref: "61142", name: "Orange", rgb: "#d9732a", note: "", favorite: false, qty: 1, lengthM: 1000, usedM: 90 },
  { id: "gun-61186", brand: "Gunold", ref: "61186", name: "Anthracite", rgb: "#3a3a3d", note: "", favorite: false, qty: 1, lengthM: 1000, usedM: 40 },
];

// ---------- Collections (3) ----------
export const collections: Collection[] = [
  { id: 1, name: "Cadeaux de Noël", kind: "projet", count: 3 },
  { id: 2, name: "Monogrammes", kind: "collection", count: 4 },
  { id: 3, name: "Animaux de la forêt", kind: "collection", count: 3 },
];

// ---------- Envois (6, tous les statuts) ----------
export const sendRecords: SendRecord[] = [
  { id: 106, patternId: 1, title: "Rose ancienne", remoteName: "ROSE_ANC.EXP", simulated: false, startedAt: "2026-12-09T09:50:00", status: "running" },
  { id: 105, patternId: 2, title: "Monogramme A", remoteName: "MONO_A.EXP", simulated: false, startedAt: "2026-12-09T09:30:00", finishedAt: "2026-12-09T09:30:42", status: "ok" },
  { id: 104, patternId: 6, title: "Hibou rond", remoteName: "HIBOU_6X10.EXP", simulated: false, startedAt: "2026-12-08T18:02:00", finishedAt: "2026-12-08T18:02:30", status: "failed", error: "Vérification impossible : la clé ne répond plus." },
  { id: 103, patternId: 5, title: "Bordure feuilles", remoteName: "BORD_FEUIL.EXP", simulated: false, startedAt: "2026-12-08T17:40:00", finishedAt: "2026-12-08T17:40:08", status: "cancelled" },
  { id: 102, patternId: 9, title: "Étoile filante", remoteName: "ETOILE.EXP", simulated: false, startedAt: "2026-12-08T17:10:00", finishedAt: "2026-12-08T17:10:25", status: "unknown", error: "La clé n'a pas confirmé la réception." },
  { id: 101, patternId: 2, title: "Monogramme A", remoteName: "MONO_A.EXP", simulated: true, startedAt: "2026-12-07T11:00:00", finishedAt: "2026-12-07T11:00:20", status: "ok" },
];

export const queue: QueueItem[] = [
  { patternId: 1, title: "Rose ancienne", progress: 0.42, status: "sending" },
  { patternId: 6, title: "Hibou rond", progress: 0, status: "pending" },
  { patternId: 5, title: "Bordure feuilles", progress: 0, status: "cancelled" },
];

// File « À broder » (ordre = ordre de broderie)
export const toEmbroider: number[] = [2, 1, 6];

// ---------- Journal de broderie (2) ----------
export const embroideryLog: EmbroideryEntry[] = [
  { id: 1, patternId: 2, title: "Monogramme A", embroideredAt: "2026-11-30", fabric: "Lin naturel", hoop: "Cadre 100×100", notes: "Tension un peu serrée, RAS." },
  { id: 2, patternId: 1, title: "Rose ancienne", embroideredAt: "2026-12-04", fabric: "Coton blanc", hoop: "Cadre 130×180", notes: "Ajouter du stabilisateur la prochaine fois." },
];

// ---------- États de la clé (un par kind) ----------
const sd = { present: true, totalMb: 7580, freeMb: 7312 };
export const keyStatuses: Record<KeyStatus["kind"], KeyStatus> = {
  unconfigured: { kind: "unconfigured", simulated: false, mode: "usb_msc", firmware: "—", sd: { present: false, totalMb: 0, freeMb: 0 }, deviceScreen: "idle" },
  unknown: { kind: "unknown", simulated: false, mode: "usb_msc", firmware: "1.5.0", sd, deviceScreen: "idle" },
  online: { kind: "online", simulated: false, mode: "usb_msc", ip: "192.168.1.42", firmware: "1.5.0", sd, rssi: -58, sleeping: false, screenOn: true, otaAvailable: true, deviceScreen: "ready" },
  busy: { kind: "busy", simulated: false, mode: "uploading", ip: "192.168.1.42", firmware: "1.5.0", sd, rssi: -61, sleeping: false, screenOn: true, deviceScreen: "do_not_remove" },
  offline: { kind: "offline", simulated: false, mode: "usb_msc", firmware: "1.5.0", sd, deviceScreen: "idle" },
};
// Variantes d'écran physique (160×80) à maquetter
export const deviceScreenSamples: Pick<KeyStatus, "deviceScreen" | "sd">[] = [
  { deviceScreen: "do_not_remove", sd }, { deviceScreen: "ready", sd },
  { deviceScreen: "no_sd", sd: { present: false, totalMb: 0, freeMb: 0 } },
  { deviceScreen: "updating", sd }, { deviceScreen: "identify", sd },
];
export const simulatedKey: KeyStatus = { ...keyStatuses.online, simulated: true, ip: "simulation" };

// ---------- Préréglages d'énergie ----------
export const keyPresets: Record<Exclude<KeyConfig["preset"], "custom">, KeyConfig> = {
  reactive: { preset: "reactive", sleepAfterS: 1800, brightness: 80, dimAfterS: 120, screenMode: "always_on", cpuActiveMhz: 240, txPowerDbm: 19.5 },
  balanced: { preset: "balanced", sleepAfterS: 600, brightness: 60, dimAfterS: 60, screenMode: "auto", cpuActiveMhz: 160, txPowerDbm: 15 },
  cool: { preset: "cool", sleepAfterS: 120, brightness: 35, dimAfterS: 20, screenMode: "off", cpuActiveMhz: 160, txPowerDbm: 8.5 },
};
export const keyConfig: KeyConfig = { ...keyPresets.balanced };

// ---------- Réglages par défaut ----------
export const defaultSettings: Settings = {
  theme_mode: "jour", ui_language: "auto", ui_density: "comfortable", reduce_animations: false, grid_zoom: 1,
  sidebar_order: ["library", "folders", "tags", "collections", "machine"],
  dongle_mode: "simulation", onboarding_done: false, autotag_enabled: true,
};

// ---------- Bibliothèques (3) ----------
export const libraries: Library[] = [
  { id: "lib-1", name: "Atelier", color: "bleu", patternCount: 12 },
  { id: "lib-2", name: "Cadeaux", color: "rose", patternCount: 5 },
  { id: "lib-3", name: "Archives", color: "gris", patternCount: 38 },
];
