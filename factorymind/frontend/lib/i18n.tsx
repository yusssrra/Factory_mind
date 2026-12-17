"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";

/* UI strings for the main navigation and the most used labels. Answers from the assistant follow the language of
   the question (handled by the API). Translations were written for this project and should be reviewed by native
   speakers on the shop floor before go-live. */

export const LANGS = [
  { code: "en", name: "English", speech: "en-IN" },
  { code: "hi", name: "हिन्दी", speech: "hi-IN" },
  { code: "mr", name: "मराठी", speech: "mr-IN" },
  { code: "ml", name: "മലയാളം", speech: "ml-IN" },
  { code: "ta", name: "தமிழ்", speech: "ta-IN" },
  { code: "te", name: "తెలుగు", speech: "te-IN" },
  { code: "kn", name: "ಕನ್ನಡ", speech: "kn-IN" },
  { code: "bn", name: "বাংলা", speech: "bn-IN" },
  { code: "gu", name: "ગુજરાતી", speech: "gu-IN" },
] as const;
export type Lang = (typeof LANGS)[number]["code"];

export const KEYS = [
  "dashboard", "twin", "assistant", "troubleshoot", "graph", "assets", "workOrders", "pm", "inventory", "team",
  "reports", "costs", "models", "knowledge", "notifications", "admin", "logout", "login", "username", "password",
  "ask", "send", "speak", "listen", "approve", "issuePermit", "start", "complete", "verify", "cancel", "save",
  "status", "priority", "asset", "assignedTo", "due", "health", "rul", "alerts", "openWorkOrders", "language",
  "myJobs", "skipToContent", "menu", "offline",
] as const;
export type Key = (typeof KEYS)[number];

type Dict = Record<Key, string>;

const en: Dict = {
  dashboard: "Dashboard", twin: "Digital Twin", assistant: "AI Assistant", troubleshoot: "Troubleshoot", graph: "Knowledge Graph",
  assets: "Assets", workOrders: "Work Orders", pm: "PM Calendar", inventory: "Spare Parts", team: "Team", reports: "Reports",
  costs: "Cost Optimizer", models: "Model Monitoring", knowledge: "Knowledge Base", notifications: "Notifications", admin: "Admin",
  logout: "Sign out", login: "Sign in", username: "Username", password: "Password", ask: "Ask a maintenance question",
  send: "Send", speak: "Speak", listen: "Read aloud", approve: "Approve", issuePermit: "Issue permit", start: "Start work",
  complete: "Complete", verify: "Verify", cancel: "Cancel", save: "Save", status: "Status", priority: "Priority", asset: "Asset",
  assignedTo: "Assigned to", due: "Due", health: "Health", rul: "Remaining life", alerts: "Alerts", openWorkOrders: "Open work orders",
  language: "Language", myJobs: "My jobs", skipToContent: "Skip to main content", menu: "Menu", offline: "Offline - showing saved data",
};

const hi: Dict = {
  dashboard: "डैशबोर्ड", twin: "डिजिटल ट्विन", assistant: "एआई सहायक", troubleshoot: "समस्या निवारण", graph: "नॉलेज ग्राफ",
  assets: "मशीनें", workOrders: "कार्य आदेश", pm: "पीएम कैलेंडर", inventory: "स्पेयर पार्ट्स", team: "टीम", reports: "रिपोर्ट",
  costs: "लागत अनुकूलन", models: "मॉडल निगरानी", knowledge: "ज्ञान भंडार", notifications: "सूचनाएँ", admin: "एडमिन",
  logout: "साइन आउट", login: "साइन इन", username: "उपयोगकर्ता नाम", password: "पासवर्ड", ask: "रखरखाव से जुड़ा प्रश्न पूछें",
  send: "भेजें", speak: "बोलें", listen: "सुनें", approve: "स्वीकृत करें", issuePermit: "परमिट जारी करें", start: "काम शुरू करें",
  complete: "पूरा करें", verify: "सत्यापित करें", cancel: "रद्द करें", save: "सहेजें", status: "स्थिति", priority: "प्राथमिकता", asset: "मशीन",
  assignedTo: "सौंपा गया", due: "नियत तिथि", health: "स्वास्थ्य", rul: "शेष जीवन", alerts: "अलर्ट", openWorkOrders: "खुले कार्य आदेश",
  language: "भाषा", myJobs: "मेरे काम", skipToContent: "मुख्य सामग्री पर जाएँ", menu: "मेनू", offline: "ऑफ़लाइन - सहेजा गया डेटा",
};

const mr: Dict = {
  dashboard: "डॅशबोर्ड", twin: "डिजिटल ट्विन", assistant: "एआय सहाय्यक", troubleshoot: "बिघाड शोध", graph: "नॉलेज ग्राफ",
  assets: "यंत्रे", workOrders: "कार्य आदेश", pm: "पीएम दिनदर्शिका", inventory: "सुटे भाग", team: "टीम", reports: "अहवाल",
  costs: "खर्च अनुकूलन", models: "मॉडेल देखरेख", knowledge: "ज्ञान भांडार", notifications: "सूचना", admin: "प्रशासक",
  logout: "बाहेर पडा", login: "साइन इन", username: "वापरकर्ता नाव", password: "पासवर्ड", ask: "देखभालीबद्दल प्रश्न विचारा",
  send: "पाठवा", speak: "बोला", listen: "ऐका", approve: "मंजूर करा", issuePermit: "परवाना द्या", start: "काम सुरू करा",
  complete: "पूर्ण करा", verify: "तपासा", cancel: "रद्द करा", save: "जतन करा", status: "स्थिती", priority: "प्राधान्य", asset: "यंत्र",
  assignedTo: "सोपवले", due: "देय तारीख", health: "आरोग्य", rul: "उर्वरित आयुष्य", alerts: "इशारे", openWorkOrders: "खुले कार्य आदेश",
  language: "भाषा", myJobs: "माझी कामे", skipToContent: "मुख्य मजकुराकडे जा", menu: "मेनू", offline: "ऑफलाइन - जतन केलेला डेटा",
};

const ml: Dict = {
  dashboard: "ഡാഷ്‌ബോർഡ്", twin: "ഡിജിറ്റൽ ട്വിൻ", assistant: "എഐ സഹായി", troubleshoot: "തകരാർ കണ്ടെത്തൽ", graph: "നോളജ് ഗ്രാഫ്",
  assets: "യന്ത്രങ്ങൾ", workOrders: "വർക്ക് ഓർഡറുകൾ", pm: "പിഎം കലണ്ടർ", inventory: "സ്പെയർ പാർട്സ്", team: "ടീം", reports: "റിപ്പോർട്ടുകൾ",
  costs: "ചെലവ് ഒപ്റ്റിമൈസർ", models: "മോഡൽ നിരീക്ഷണം", knowledge: "വിജ്ഞാന ശേഖരം", notifications: "അറിയിപ്പുകൾ", admin: "അഡ്മിൻ",
  logout: "സൈൻ ഔട്ട്", login: "സൈൻ ഇൻ", username: "ഉപയോക്തൃനാമം", password: "പാസ്‌വേഡ്", ask: "മെയിന്റനൻസ് ചോദ്യം ചോദിക്കൂ",
  send: "അയക്കുക", speak: "സംസാരിക്കുക", listen: "വായിച്ചു കേൾപ്പിക്കുക", approve: "അംഗീകരിക്കുക", issuePermit: "പെർമിറ്റ് നൽകുക",
  start: "ജോലി തുടങ്ങുക", complete: "പൂർത്തിയാക്കുക", verify: "പരിശോധിക്കുക", cancel: "റദ്ദാക്കുക", save: "സേവ് ചെയ്യുക", status: "നില",
  priority: "മുൻഗണന", asset: "യന്ത്രം", assignedTo: "ഏൽപ്പിച്ചത്", due: "അവസാന തീയതി", health: "ആരോഗ്യം", rul: "ശേഷിക്കുന്ന ആയുസ്സ്",
  alerts: "മുന്നറിയിപ്പുകൾ", openWorkOrders: "തുറന്ന വർക്ക് ഓർഡറുകൾ", language: "ഭാഷ", myJobs: "എന്റെ ജോലികൾ",
  skipToContent: "പ്രധാന ഉള്ളടക്കത്തിലേക്ക് പോകുക", menu: "മെനു", offline: "ഓഫ്‌ലൈൻ - സൂക്ഷിച്ച ഡാറ്റ",
};

const ta: Dict = {
  dashboard: "டாஷ்போர்டு", twin: "டிஜிட்டல் இரட்டை", assistant: "AI உதவியாளர்", troubleshoot: "கோளாறு கண்டறிதல்", graph: "அறிவு வரைபடம்",
  assets: "இயந்திரங்கள்", workOrders: "பணி ஆணைகள்", pm: "PM நாட்காட்டி", inventory: "உதிரி பாகங்கள்", team: "குழு", reports: "அறிக்கைகள்",
  costs: "செலவு மேம்படுத்தல்", models: "மாடல் கண்காணிப்பு", knowledge: "அறிவுக் களஞ்சியம்", notifications: "அறிவிப்புகள்", admin: "நிர்வாகம்",
  logout: "வெளியேறு", login: "உள்நுழை", username: "பயனர் பெயர்", password: "கடவுச்சொல்", ask: "பராமரிப்பு கேள்வி கேளுங்கள்",
  send: "அனுப்பு", speak: "பேசு", listen: "கேள்", approve: "ஒப்புதல்", issuePermit: "அனுமதி வழங்கு", start: "பணியைத் தொடங்கு",
  complete: "முடி", verify: "சரிபார்", cancel: "ரத்து", save: "சேமி", status: "நிலை", priority: "முன்னுரிமை", asset: "இயந்திரம்",
  assignedTo: "ஒதுக்கப்பட்டவர்", due: "கெடு", health: "ஆரோக்கியம்", rul: "மீதமுள்ள ஆயுள்", alerts: "எச்சரிக்கைகள்",
  openWorkOrders: "திறந்த பணி ஆணைகள்", language: "மொழி", myJobs: "என் பணிகள்", skipToContent: "முதன்மை உள்ளடக்கத்திற்குச் செல்",
  menu: "பட்டி", offline: "ஆஃப்லைன் - சேமித்த தரவு",
};

const te: Dict = {
  dashboard: "డాష్‌బోర్డ్", twin: "డిజిటల్ ట్విన్", assistant: "AI సహాయకుడు", troubleshoot: "లోపం గుర్తింపు", graph: "నాలెడ్జ్ గ్రాఫ్",
  assets: "యంత్రాలు", workOrders: "వర్క్ ఆర్డర్లు", pm: "PM క్యాలెండర్", inventory: "విడి భాగాలు", team: "బృందం", reports: "నివేదికలు",
  costs: "ఖర్చు ఆప్టిమైజర్", models: "మోడల్ పర్యవేక్షణ", knowledge: "జ్ఞాన భాండారం", notifications: "నోటిఫికేషన్లు", admin: "అడ్మిన్",
  logout: "సైన్ అవుట్", login: "సైన్ ఇన్", username: "వినియోగదారు పేరు", password: "పాస్‌వర్డ్", ask: "నిర్వహణ ప్రశ్న అడగండి",
  send: "పంపు", speak: "మాట్లాడు", listen: "వినండి", approve: "ఆమోదించు", issuePermit: "పర్మిట్ ఇవ్వు", start: "పని ప్రారంభించు",
  complete: "పూర్తి చేయి", verify: "ధృవీకరించు", cancel: "రద్దు", save: "సేవ్", status: "స్థితి", priority: "ప్రాధాన్యత", asset: "యంత్రం",
  assignedTo: "కేటాయించినది", due: "గడువు", health: "ఆరోగ్యం", rul: "మిగిలిన జీవితకాలం", alerts: "హెచ్చరికలు",
  openWorkOrders: "తెరిచిన వర్క్ ఆర్డర్లు", language: "భాష", myJobs: "నా పనులు", skipToContent: "ప్రధాన విషయానికి వెళ్ళు",
  menu: "మెను", offline: "ఆఫ్‌లైన్ - సేవ్ చేసిన డేటా",
};

const kn: Dict = {
  dashboard: "ಡ್ಯಾಶ್‌ಬೋರ್ಡ್", twin: "ಡಿಜಿಟಲ್ ಟ್ವಿನ್", assistant: "AI ಸಹಾಯಕ", troubleshoot: "ದೋಷ ಪತ್ತೆ", graph: "ಜ್ಞಾನ ಗ್ರಾಫ್",
  assets: "ಯಂತ್ರಗಳು", workOrders: "ಕೆಲಸದ ಆದೇಶಗಳು", pm: "PM ಕ್ಯಾಲೆಂಡರ್", inventory: "ಬಿಡಿ ಭಾಗಗಳು", team: "ತಂಡ", reports: "ವರದಿಗಳು",
  costs: "ವೆಚ್ಚ ಆಪ್ಟಿಮೈಸರ್", models: "ಮಾದರಿ ಮೇಲ್ವಿಚಾರಣೆ", knowledge: "ಜ್ಞಾನ ಭಂಡಾರ", notifications: "ಅಧಿಸೂಚನೆಗಳು", admin: "ಆಡಳಿತ",
  logout: "ಸೈನ್ ಔಟ್", login: "ಸೈನ್ ಇನ್", username: "ಬಳಕೆದಾರ ಹೆಸರು", password: "ಪಾಸ್‌ವರ್ಡ್", ask: "ನಿರ್ವಹಣೆ ಪ್ರಶ್ನೆ ಕೇಳಿ",
  send: "ಕಳುಹಿಸಿ", speak: "ಮಾತನಾಡಿ", listen: "ಕೇಳಿ", approve: "ಅನುಮೋದಿಸಿ", issuePermit: "ಪರವಾನಗಿ ನೀಡಿ", start: "ಕೆಲಸ ಆರಂಭಿಸಿ",
  complete: "ಪೂರ್ಣಗೊಳಿಸಿ", verify: "ಪರಿಶೀಲಿಸಿ", cancel: "ರದ್ದುಮಾಡಿ", save: "ಉಳಿಸಿ", status: "ಸ್ಥಿತಿ", priority: "ಆದ್ಯತೆ", asset: "ಯಂತ್ರ",
  assignedTo: "ನಿಯೋಜಿತರು", due: "ಗಡುವು", health: "ಆರೋಗ್ಯ", rul: "ಉಳಿದ ಆಯುಷ್ಯ", alerts: "ಎಚ್ಚರಿಕೆಗಳು", openWorkOrders: "ತೆರೆದ ಕೆಲಸದ ಆದೇಶಗಳು",
  language: "ಭಾಷೆ", myJobs: "ನನ್ನ ಕೆಲಸಗಳು", skipToContent: "ಮುಖ್ಯ ವಿಷಯಕ್ಕೆ ಹೋಗಿ", menu: "ಮೆನು", offline: "ಆಫ್‌ಲೈನ್ - ಉಳಿಸಿದ ಡೇಟಾ",
};

const bn: Dict = {
  dashboard: "ড্যাশবোর্ড", twin: "ডিজিটাল টুইন", assistant: "এআই সহকারী", troubleshoot: "ত্রুটি নির্ণয়", graph: "নলেজ গ্রাফ",
  assets: "যন্ত্র", workOrders: "কাজের আদেশ", pm: "পিএম ক্যালেন্ডার", inventory: "খুচরা যন্ত্রাংশ", team: "দল", reports: "রিপোর্ট",
  costs: "খরচ অপ্টিমাইজার", models: "মডেল পর্যবেক্ষণ", knowledge: "জ্ঞানভান্ডার", notifications: "বিজ্ঞপ্তি", admin: "অ্যাডমিন",
  logout: "সাইন আউট", login: "সাইন ইন", username: "ব্যবহারকারীর নাম", password: "পাসওয়ার্ড", ask: "রক্ষণাবেক্ষণ সংক্রান্ত প্রশ্ন করুন",
  send: "পাঠান", speak: "বলুন", listen: "শুনুন", approve: "অনুমোদন", issuePermit: "পারমিট দিন", start: "কাজ শুরু",
  complete: "সম্পন্ন", verify: "যাচাই", cancel: "বাতিল", save: "সংরক্ষণ", status: "অবস্থা", priority: "অগ্রাধিকার", asset: "যন্ত্র",
  assignedTo: "দায়িত্বপ্রাপ্ত", due: "নির্ধারিত তারিখ", health: "স্বাস্থ্য", rul: "অবশিষ্ট আয়ু", alerts: "সতর্কতা", openWorkOrders: "খোলা কাজের আদেশ",
  language: "ভাষা", myJobs: "আমার কাজ", skipToContent: "মূল বিষয়বস্তুতে যান", menu: "মেনু", offline: "অফলাইন - সংরক্ষিত ডেটা",
};

const gu: Dict = {
  dashboard: "ડેશબોર્ડ", twin: "ડિજિટલ ટ્વિન", assistant: "AI સહાયક", troubleshoot: "ખામી શોધ", graph: "નોલેજ ગ્રાફ",
  assets: "મશીનો", workOrders: "વર્ક ઓર્ડર", pm: "PM કેલેન્ડર", inventory: "સ્પેર પાર્ટ્સ", team: "ટીમ", reports: "અહેવાલો",
  costs: "ખર્ચ ઑપ્ટિમાઇઝર", models: "મોડેલ નિરીક્ષણ", knowledge: "જ્ઞાન ભંડાર", notifications: "સૂચનાઓ", admin: "એડમિન",
  logout: "સાઇન આઉટ", login: "સાઇન ઇન", username: "વપરાશકર્તા નામ", password: "પાસવર્ડ", ask: "જાળવણી અંગે પ્રશ્ન પૂછો",
  send: "મોકલો", speak: "બોલો", listen: "સાંભળો", approve: "મંજૂર કરો", issuePermit: "પરમિટ આપો", start: "કામ શરૂ કરો",
  complete: "પૂર્ણ કરો", verify: "ચકાસો", cancel: "રદ કરો", save: "સાચવો", status: "સ્થિતિ", priority: "પ્રાથમિકતા", asset: "મશીન",
  assignedTo: "સોંપાયેલ", due: "નિયત તારીખ", health: "આરોગ્ય", rul: "બાકી આયુષ્ય", alerts: "ચેતવણીઓ", openWorkOrders: "ખુલ્લા વર્ક ઓર્ડર",
  language: "ભાષા", myJobs: "મારાં કામ", skipToContent: "મુખ્ય સામગ્રી પર જાઓ", menu: "મેનુ", offline: "ઑફલાઇન - સાચવેલ ડેટા",
};

export const DICTS: Record<Lang, Dict> = { en, hi, mr, ml, ta, te, kn, bn, gu };

type Ctx = { lang: Lang; setLang: (l: Lang) => void; t: (k: Key) => string; speechLang: string };
const I18n = createContext<Ctx>({ lang: "en", setLang: () => {}, t: (k) => en[k], speechLang: "en-IN" });

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<Lang>("en");
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem("fm_lang") as Lang | null;
      if (saved && saved in DICTS) setLangState(saved);
    } catch {
      /* ignore */
    }
  }, []);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    try {
      window.localStorage.setItem("fm_lang", l);
    } catch {
      /* ignore */
    }
  }, []);
  const t = useCallback((k: Key) => DICTS[lang][k] || en[k], [lang]);
  const speechLang = LANGS.find((l) => l.code === lang)?.speech || "en-IN";
  return <I18n.Provider value={{ lang, setLang, t, speechLang }}>{children}</I18n.Provider>;
}

export const useI18n = () => useContext(I18n);
