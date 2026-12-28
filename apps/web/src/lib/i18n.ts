export type Locale = "en" | "hi" | "kn";

export interface TranslationDict {
  myTables: string;
  tasks: string;
  floor: string;
  profile: string;
  activeTables: string;
  covers: string;
  openTasks: string;
  urgentNotes: string;
  lastSync: string;
  offlineBanner: string;
  reconnect: string;
  lowLightMode: string;
  language: string;
  signOut: string;
  acknowledgeNote: string;
  noteReviewedOnly: string;
  guestsLeft: string;
  tableReady: string;
  requestAssistance: string;
  updateStage: string;
  accept: string;
  start: string;
  complete: string;
  escalate: string;
  noTasks: string;
  stages: Record<string, string>;
  taskTypes: Record<string, string>;
}

const EN: TranslationDict = {
  myTables: "My Tables",
  tasks: "Tasks",
  floor: "Floor",
  profile: "Profile",
  activeTables: "Active",
  covers: "Covers",
  openTasks: "Tasks",
  urgentNotes: "Notes",
  lastSync: "Synced",
  offlineBanner: "Offline — showing last snapshot (read-only)",
  reconnect: "Reconnect",
  lowLightMode: "Low-light dark theme",
  language: "Language",
  signOut: "Sign out",
  acknowledgeNote: "Acknowledge Note",
  noteReviewedOnly: "Confirming means you reviewed this note; it does not resolve any allergy risk.",
  guestsLeft: "Guests departed",
  tableReady: "Table ready",
  requestAssistance: "Request help",
  updateStage: "Update stage",
  accept: "Accept",
  start: "Start",
  complete: "Complete",
  escalate: "Escalate",
  noTasks: "No pending tasks in your scope.",
  stages: {
    NEWLY_SEATED: "Newly seated",
    MENU_PROVIDED: "Menu provided",
    ORDERING: "Taking order",
    ORDER_TAKEN: "Order taken",
    STARTERS_SERVED: "Starters served",
    DINING: "Dining",
    MAIN_SERVED: "Main course served",
    DESSERT: "Dessert",
    DESSERT_SERVED: "Dessert served",
    BILL_REQUESTED: "Bill requested",
    PAYMENT: "Payment",
    PAYMENT_COMPLETED: "Payment completed",
    FINISHING: "Finishing",
    CLEANING: "Cleaning",
  },
  taskTypes: {
    NEW_GUESTS_SEATED: "New guests seated",
    WATER_REQUESTED: "Water requested",
    HIGH_CHAIR_REQUIRED: "High chair required",
    SERVICE_ASSISTANCE: "Service assistance",
    BIRTHDAY_ARRANGEMENT: "Birthday arrangement",
    ACCESSIBILITY_ASSISTANCE: "Accessibility assistance",
    BILL_REQUESTED: "Bill requested",
    TABLE_CLEANING: "Table cleaning",
    MANAGER_ASSISTANCE: "Manager assistance",
  },
};

const HI: TranslationDict = {
  ...EN,
  myTables: "मेरी मेज़ें",
  tasks: "कार्य",
  floor: "फ़्लोर",
  profile: "प्रोफ़ाइल",
  activeTables: "सक्रिय",
  covers: "मेहमान",
  openTasks: "कार्य",
  urgentNotes: "नोट्स",
  lastSync: "सिंक",
  offlineBanner: "ऑफ़लाइन — अंतिम स्थिति दिखाई जा रही है",
  reconnect: "पुनः जोड़ें",
  lowLightMode: "कम रोशनी डार्क थीम",
  language: "भाषा",
  signOut: "साइन आउट",
  acknowledgeNote: "नोट देखा",
  guestsLeft: "मेहमान चले गए",
  tableReady: "मेज़ तैयार",
  requestAssistance: "मदद मांगें",
  updateStage: "चरण बदलें",
  accept: "स्वीकार करें",
  start: "शुरू करें",
  complete: "पूरा हुआ",
  escalate: "आगे भेजें",
  noTasks: "कोई लंबित कार्य नहीं है।",
  stages: {
    ...EN.stages,
    NEWLY_SEATED: "अभी बैठे",
    MENU_PROVIDED: "मेनू दिया",
    ORDER_TAKEN: "ऑर्डर लिया",
    STARTERS_SERVED: "स्टार्टर परोसे",
    MAIN_SERVED: "मुख्य भोजन परोसा",
    DESSERT_SERVED: "मिठाई परोसी",
    BILL_REQUESTED: "बिल मांगा गया",
    PAYMENT_COMPLETED: "भुगतान पूरा",
    CLEANING: "सफ़ाई",
  },
};

const KN: TranslationDict = {
  ...EN,
  myTables: "ನನ್ನ ಟೇಬಲ್‌ಗಳು",
  tasks: "ಕಾರ್ಯಗಳು",
  floor: "ಫ್ಲೋರ್",
  profile: "ಪ್ರೊಫೈಲ್",
  activeTables: "ಸಕ್ರಿಯ",
  covers: "ಅತಿಥಿಗಳು",
  openTasks: "ಕಾರ್ಯಗಳು",
  urgentNotes: "ಟಿಪ್ಪಣಿಗಳು",
  lastSync: "ಸಿಂಕ್",
  offlineBanner: "ಆಫ್‌ಲೈನ್ — ಕೊನೆಯ ಸ್ಥಿತಿ ತೋರಿಸಲಾಗುತ್ತಿದೆ",
  reconnect: "ಮತ್ತೆ ಸಂಪರ್ಕಿಸಿ",
  lowLightMode: "ಕಡಿಮೆ ಬೆಳಕಿನ ಡಾರ್ಕ್ ಥೀಮ್",
  language: "ಭಾಷೆ",
  signOut: "ಸೈನ್ ಔಟ್",
  acknowledgeNote: "ಟಿಪ್ಪಣಿ ನೋಡಲಾಗಿದೆ",
  guestsLeft: "ಅತಿಥಿಗಳು ತೆರಳಿದರು",
  tableReady: "ಟೇಬಲ್ ಸಿದ್ಧ",
  requestAssistance: "ಸಹಾಯ ಕೇಳಿ",
  updateStage: "ಹಂತ ಬದಲಿಸಿ",
  accept: "ಒಪ್ಪಿಕೊಳ್ಳಿ",
  start: "ಪ್ರಾರಂಭಿಸಿ",
  complete: "ಪೂರ್ಣಗೊಂಡಿದೆ",
  escalate: "ಮ್ಯಾನೇಜರ್‌ಗೆ ಕಳುಹಿಸಿ",
  noTasks: "ಯಾವುದೇ ಬಾಕಿ ಕಾರ್ಯಗಳಿಲ್ಲ.",
  stages: {
    ...EN.stages,
    NEWLY_SEATED: "ಹೊಸದಾಗಿ ಕುಳಿತಿದ್ದಾರೆ",
    MENU_PROVIDED: "ಮೆನು ನೀಡಲಾಗಿದೆ",
    ORDER_TAKEN: "ಆರ್ಡರ್ ತೆಗೆದುಕೊಳ್ಳಲಾಗಿದೆ",
    STARTERS_SERVED: "ಸ್ಟಾರ್ಟರ್ಸ್ ಬಡಿಸಲಾಗಿದೆ",
    MAIN_SERVED: "ಮುಖ್ಯ ಊಟ ಬಡಿಸಲಾಗಿದೆ",
    DESSERT_SERVED: "ಸಿಹಿತಿಂಡಿ ಬಡಿಸಲಾಗಿದೆ",
    BILL_REQUESTED: "ಬಿಲ್ ಕೇಳಲಾಗಿದೆ",
    PAYMENT_COMPLETED: "ಪಾವತಿ ಪೂರ್ಣ",
    CLEANING: "ಸ್ವಚ್ಛತೆ",
  },
};

export const TRANSLATIONS: Record<Locale, TranslationDict> = { en: EN, hi: HI, kn: KN };

export function getTranslations(locale: Locale): TranslationDict {
  return TRANSLATIONS[locale] || EN;
}
