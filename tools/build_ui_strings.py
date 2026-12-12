"""Write web/i18n/{hi,te,ta,ml}.json in the exact key order of en.json.

Run: python tools/build_ui_strings.py
Fails loudly if a language is missing a key or has one English does not have, so the
interface can never fall back to a blank string.
"""
import json
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web" / "i18n"

REVIEW = "Drafted by Claude; to be checked by a native {} speaker."

HI = {
    "app_name": "RentRight", "tagline": "किराया अनुबंध पर हस्ताक्षर करने से पहले उसे जाँच लें।",
    "language": "भाषा", "add_title": "अनुबंध जोड़ें", "take_photos": "पन्नों की फ़ोटो लें",
    "choose_files": "PDF या फ़ोटो चुनें", "paste_tab": "इसके बजाय टेक्स्ट चिपकाएँ",
    "paste_placeholder": "अनुबंध का टेक्स्ट यहाँ चिपकाएँ", "pages_added": "{n} पन्ने जोड़े गए",
    "move_up": "ऊपर ले जाएँ", "move_down": "नीचे ले जाएँ", "remove": "हटाएँ", "page": "पन्ना {n}",
    "questions_title": "तीन छोटे सवाल", "questions_why": "इनसे तय होता है कि मकान पर कौन-सा कानून लागू है।",
    "q_rent": "मासिक किराया (₹)", "q_rent_hint": "खाली छोड़ें तो अनुबंध से पढ़ लिया जाएगा।",
    "q_age": "इमारत कितनी पुरानी है?", "age_new": "15 साल से कम", "age_old": "15 साल या उससे ज़्यादा",
    "age_unknown": "मुझे नहीं पता", "q_area": "मकान कहाँ है?", "area_bengaluru": "बेंगलुरु",
    "area_other_corporation": "कोई दूसरा शहर (मैसूरु, हुबली-धारवाड़, मंगलुरु…)",
    "area_city_municipal_council": "कस्बा", "area_other": "कहीं और", "q_use": "यह किस लिए है?",
    "use_residential": "रहने के लिए", "use_commercial": "दुकान या दफ़्तर", "check": "अनुबंध जाँचें",
    "need_input": "पहले फ़ोटो, PDF जोड़ें या टेक्स्ट चिपकाएँ।", "stage_reading_pages": "पन्ने पढ़े जा रहे हैं",
    "stage_finding_clauses": "शर्तें ढूँढी जा रही हैं", "stage_checking_law": "कानून से मिलान हो रहा है",
    "stage_translating": "अनुवाद हो रहा है",
    "working_note": "लैपटॉप पर इसमें कुछ मिनट लग सकते हैं। यह पेज खुला रखें।",
    "failed": "जाँच पूरी नहीं हो सकी", "try_again": "फिर से शुरू करें", "summary_title": "हमें क्या मिला",
    "need_attention": "ध्यान देने योग्य", "worth_noting": "जानने योग्य", "look_standard": "सामान्य लगती हैं",
    "vague_notes": "{n} अस्पष्ट वाक्यांश रेखांकित", "glance": "अनुबंध एक नज़र में", "f_rent": "मासिक किराया",
    "f_deposit": "जमा राशि", "f_deposit_months": "{n} महीने का किराया", "f_dates": "तारीखें",
    "f_lock_in": "लॉक-इन", "f_notice": "खाली करने का नोटिस", "f_notice_value": "आप: {t} · मकान मालिक: {l}",
    "f_increase": "किराया बढ़ोतरी", "f_renewal": "नवीनीकरण", "renewal_automatic": "अपने आप नवीनीकृत होता है",
    "renewal_by_mutual_consent": "दोनों की सहमति से ही", "renewal_not_mentioned": "उल्लेख नहीं है",
    "not_stated": "नहीं बताया गया", "days": "{n} दिन", "months": "{n} महीने", "clauses": "हर शर्त",
    "filter_attention": "ध्यान देने योग्य", "filter_noting": "जानने योग्य", "filter_all": "सभी",
    "cat_registration_duration": "अवधि और पंजीकरण", "cat_security_deposit": "जमा राशि",
    "cat_damage_wear_and_tear": "नुकसान और हालत", "cat_maintenance_repairs": "मरम्मत",
    "cat_rent_and_charges": "किराया और शुल्क", "cat_lock_in_termination": "छोड़ना और नोटिस",
    "cat_eviction_default": "चूक और बेदखली", "cat_landlord_entry": "मकान मालिक का आना",
    "cat_other": "अन्य", "preamble": "पक्ष और संपत्ति", "clause_n": "शर्त {n}",
    "status_standard": "सामान्य लगती है", "status_note": "अस्पष्ट शब्द", "what": "इसमें क्या लिखा है",
    "why": "यह क्यों मायने रखता है", "ask": "मकान मालिक से पूछें", "based_on": "किस आधार पर",
    "reference_pattern": "निष्पक्षता का पैटर्न (कानून नहीं)", "verify": "सत्यापित करना है",
    "read_law": "धारा पढ़ें", "open_source": "आधिकारिक स्रोत खोलें",
    "law_missing": "इस धारा का पाठ अभी इस ऐप में नहीं जोड़ा गया है।", "show_on_page": "पन्ने पर दिखाएँ",
    "vague_title": "अस्पष्ट शब्द",
    "manual_review": "अपने आप जाँचा नहीं जा सका। यह शर्त खुद पढ़ें।",
    "translated_note": "जाँच के लिए इस अनुबंध का अंग्रेज़ी में अनुवाद किया गया। मूल पाठ दिखाया गया है।",
    "actions": "हस्ताक्षर करने से पहले", "share_whatsapp": "सवाल WhatsApp पर भेजें",
    "copy_questions": "सवाल कॉपी करें", "copied": "कॉपी हो गया", "print_sheet": "सवालों की शीट प्रिंट करें",
    "ask_title": "अपने अनुबंध के बारे में पूछें",
    "ask_placeholder": "जैसे: क्या मकान मालिक मेरी पूरी जमा राशि रख सकता है?", "ask_button": "पूछें",
    "cannot_tell": "इस अनुबंध में इसका जवाब नहीं है", "correction": "सुधार",
    "delete": "मेरी रिपोर्ट अभी मिटाएँ", "deleted": "आपकी रिपोर्ट मिटा दी गई।",
    "new_check": "दूसरा अनुबंध जाँचें",
    "translation_unavailable": "इस लैपटॉप पर {lang} अनुवाद सेट नहीं है, इसलिए रिपोर्ट अंग्रेज़ी में है।",
    "footer": "यह जानकारी है, कानूनी सलाह नहीं। मुफ़्त कानूनी सहायता: जिला विधिक सेवा प्राधिकरण। जाँच के बाद आपकी फ़ाइलें मिटा दी जाती हैं।",
    "close": "बंद करें",
}

TE = {
    "app_name": "RentRight", "tagline": "సంతకం చేయడానికి ముందు అద్దె ఒప్పందాన్ని పరిశీలించండి.",
    "language": "భాష", "add_title": "ఒప్పందాన్ని జోడించండి", "take_photos": "పేజీల ఫోటోలు తీయండి",
    "choose_files": "PDF లేదా ఫోటోలు ఎంచుకోండి", "paste_tab": "దానికి బదులుగా టెక్స్ట్ అతికించండి",
    "paste_placeholder": "ఒప్పందం టెక్స్ట్‌ను ఇక్కడ అతికించండి", "pages_added": "{n} పేజీలు జోడించబడ్డాయి",
    "move_up": "పైకి జరపండి", "move_down": "కిందికి జరపండి", "remove": "తీసివేయండి", "page": "పేజీ {n}",
    "questions_title": "మూడు చిన్న ప్రశ్నలు",
    "questions_why": "ఇంటికి ఏ చట్టం వర్తిస్తుందో ఇవి నిర్ణయిస్తాయి.", "q_rent": "నెలవారీ అద్దె (₹)",
    "q_rent_hint": "ఖాళీగా వదిలేస్తే ఒప్పందం నుంచి చదవబడుతుంది.", "q_age": "భవనం ఎంత పాతది?",
    "age_new": "15 సంవత్సరాల కంటే తక్కువ", "age_old": "15 సంవత్సరాలు లేదా ఎక్కువ",
    "age_unknown": "నాకు తెలియదు", "q_area": "ఇల్లు ఎక్కడ ఉంది?", "area_bengaluru": "బెంగళూరు",
    "area_other_corporation": "మరొక నగరం (మైసూరు, హుబ్బళ్లి-ధారవాడ, మంగళూరు…)",
    "area_city_municipal_council": "పట్టణం", "area_other": "మరెక్కడో", "q_use": "ఇది ఎందుకు?",
    "use_residential": "నివాసం కోసం", "use_commercial": "దుకాణం లేదా కార్యాలయం",
    "check": "ఒప్పందాన్ని పరిశీలించండి",
    "need_input": "మొదట ఫోటోలు, PDF జోడించండి లేదా టెక్స్ట్ అతికించండి.",
    "stage_reading_pages": "పేజీలు చదువుతోంది", "stage_finding_clauses": "నిబంధనలు వెతుకుతోంది",
    "stage_checking_law": "చట్టంతో సరిపోల్చుతోంది", "stage_translating": "అనువదిస్తోంది",
    "working_note": "ల్యాప్‌టాప్‌లో దీనికి కొన్ని నిమిషాలు పట్టవచ్చు. ఈ పేజీని తెరిచి ఉంచండి.",
    "failed": "పరిశీలన పూర్తి కాలేదు", "try_again": "మళ్లీ ప్రారంభించండి",
    "summary_title": "మాకు ఏమి కనిపించింది", "need_attention": "శ్రద్ధ అవసరం",
    "worth_noting": "గమనించదగినవి", "look_standard": "సాధారణంగా ఉన్నాయి",
    "vague_notes": "{n} అస్పష్ట పదబంధాలు గుర్తించబడ్డాయి", "glance": "ఒప్పందం ఒక చూపులో",
    "f_rent": "నెలవారీ అద్దె", "f_deposit": "డిపాజిట్", "f_deposit_months": "{n} నెలల అద్దె",
    "f_dates": "తేదీలు", "f_lock_in": "లాక్-ఇన్", "f_notice": "ఖాళీ చేయడానికి నోటీసు",
    "f_notice_value": "మీరు: {t} · ఇంటి యజమాని: {l}", "f_increase": "అద్దె పెంపు",
    "f_renewal": "పునరుద్ధరణ", "renewal_automatic": "తనంతట తానే పునరుద్ధరించబడుతుంది",
    "renewal_by_mutual_consent": "ఇద్దరూ అంగీకరించినప్పుడే", "renewal_not_mentioned": "ప్రస్తావించలేదు",
    "not_stated": "పేర్కొనలేదు", "days": "{n} రోజులు", "months": "{n} నెలలు",
    "clauses": "ప్రతి నిబంధన", "filter_attention": "శ్రద్ధ అవసరం", "filter_noting": "గమనించదగినవి",
    "filter_all": "అన్నీ", "cat_registration_duration": "కాలవ్యవధి మరియు నమోదు",
    "cat_security_deposit": "డిపాజిట్", "cat_damage_wear_and_tear": "నష్టం మరియు స్థితి",
    "cat_maintenance_repairs": "మరమ్మతులు", "cat_rent_and_charges": "అద్దె మరియు ఛార్జీలు",
    "cat_lock_in_termination": "ఖాళీ చేయడం మరియు నోటీసు", "cat_eviction_default": "ఎగవేత మరియు ఖాళీ చేయించడం",
    "cat_landlord_entry": "ఇంటి యజమాని ప్రవేశం", "cat_other": "ఇతరం", "preamble": "పక్షాలు మరియు ఆస్తి",
    "clause_n": "నిబంధన {n}", "status_standard": "సాధారణంగా ఉంది", "status_note": "అస్పష్ట పదాలు",
    "what": "ఇది ఏమి చెబుతుంది", "why": "ఇది ఎందుకు ముఖ్యం", "ask": "ఇంటి యజమానిని అడగండి",
    "based_on": "ఏ ఆధారంగా", "reference_pattern": "న్యాయబద్ధత నమూనా (చట్టం కాదు)",
    "verify": "ధృవీకరించాలి", "read_law": "సెక్షన్ చదవండి", "open_source": "అధికారిక మూలాన్ని తెరవండి",
    "law_missing": "ఈ సెక్షన్ పాఠం ఇంకా ఈ యాప్‌లో చేర్చలేదు.", "show_on_page": "పేజీలో చూపండి",
    "vague_title": "అస్పష్ట పదాలు",
    "manual_review": "స్వయంచాలకంగా పరిశీలించలేకపోయాం. ఈ నిబంధనను మీరే చదవండి.",
    "translated_note": "పరిశీలన కోసం ఈ ఒప్పందం ఆంగ్లంలోకి అనువదించబడింది. అసలు పాఠం చూపబడింది.",
    "actions": "సంతకం చేయడానికి ముందు", "share_whatsapp": "ప్రశ్నలను WhatsApp‌లో పంపండి",
    "copy_questions": "ప్రశ్నలను కాపీ చేయండి", "copied": "కాపీ అయింది",
    "print_sheet": "ప్రశ్నల షీట్‌ను ముద్రించండి", "ask_title": "మీ ఒప్పందం గురించి అడగండి",
    "ask_placeholder": "ఉదాహరణకు: ఇంటి యజమాని నా మొత్తం డిపాజిట్‌ను ఉంచుకోవచ్చా?",
    "ask_button": "అడగండి", "cannot_tell": "ఈ ఒప్పందంలో దీనికి సమాధానం లేదు", "correction": "సవరణ",
    "delete": "నా నివేదికను ఇప్పుడే తొలగించండి", "deleted": "మీ నివేదిక తొలగించబడింది.",
    "new_check": "మరొక ఒప్పందాన్ని పరిశీలించండి",
    "translation_unavailable": "ఈ ల్యాప్‌టాప్‌లో {lang} అనువాదం అమర్చలేదు, కాబట్టి నివేదిక ఆంగ్లంలో ఉంది.",
    "footer": "ఇది సమాచారం, న్యాయ సలహా కాదు. ఉచిత న్యాయ సహాయం: జిల్లా న్యాయ సేవల ప్రాధికార సంస్థ. పరిశీలన తర్వాత మీ ఫైళ్లు తొలగించబడతాయి.",
    "close": "మూసివేయండి",
}

TA = {
    "app_name": "RentRight", "tagline": "கையெழுத்திடும் முன் வாடகை ஒப்பந்தத்தைச் சரிபார்க்கவும்.",
    "language": "மொழி", "add_title": "ஒப்பந்தத்தைச் சேர்க்கவும்", "take_photos": "பக்கங்களைப் புகைப்படம் எடுக்கவும்",
    "choose_files": "PDF அல்லது புகைப்படங்களைத் தேர்வுசெய்யவும்", "paste_tab": "அதற்குப் பதிலாக உரையை ஒட்டவும்",
    "paste_placeholder": "ஒப்பந்த உரையை இங்கே ஒட்டவும்", "pages_added": "{n} பக்கங்கள் சேர்க்கப்பட்டன",
    "move_up": "மேலே நகர்த்து", "move_down": "கீழே நகர்த்து", "remove": "அகற்று", "page": "பக்கம் {n}",
    "questions_title": "மூன்று சிறு கேள்விகள்",
    "questions_why": "வீட்டுக்கு எந்தச் சட்டம் பொருந்தும் என்பதை இவை தீர்மானிக்கின்றன.",
    "q_rent": "மாத வாடகை (₹)", "q_rent_hint": "காலியாக விட்டால் ஒப்பந்தத்திலிருந்து படிக்கப்படும்.",
    "q_age": "கட்டிடம் எவ்வளவு பழையது?", "age_new": "15 ஆண்டுகளுக்கும் குறைவு",
    "age_old": "15 ஆண்டுகள் அல்லது அதற்கு மேல்", "age_unknown": "எனக்குத் தெரியாது",
    "q_area": "வீடு எங்கே உள்ளது?", "area_bengaluru": "பெங்களூரு",
    "area_other_corporation": "வேறு நகரம் (மைசூரு, ஹூப்ளி-தார்வாட், மங்களூரு…)",
    "area_city_municipal_council": "சிறு நகரம்", "area_other": "வேறு எங்கோ", "q_use": "இது எதற்கு?",
    "use_residential": "வசிப்பதற்கு", "use_commercial": "கடை அல்லது அலுவலகம்",
    "check": "ஒப்பந்தத்தைச் சரிபார்", "need_input": "முதலில் புகைப்படங்கள், PDF சேர்க்கவும் அல்லது உரையை ஒட்டவும்.",
    "stage_reading_pages": "பக்கங்கள் படிக்கப்படுகின்றன", "stage_finding_clauses": "விதிகள் தேடப்படுகின்றன",
    "stage_checking_law": "சட்டத்துடன் ஒப்பிடப்படுகிறது", "stage_translating": "மொழிபெயர்க்கப்படுகிறது",
    "working_note": "மடிக்கணினியில் இதற்குச் சில நிமிடங்கள் ஆகலாம். இந்தப் பக்கத்தைத் திறந்து வைக்கவும்.",
    "failed": "சரிபார்ப்பு முடியவில்லை", "try_again": "மீண்டும் தொடங்கு",
    "summary_title": "நாங்கள் கண்டறிந்தவை", "need_attention": "கவனம் தேவை",
    "worth_noting": "கவனிக்கத் தக்கவை", "look_standard": "வழக்கமாகத் தெரிகின்றன",
    "vague_notes": "{n} தெளிவற்ற சொற்றொடர்கள் அடிக்கோடிட்டுள்ளன", "glance": "ஒப்பந்தம் ஒரே பார்வையில்",
    "f_rent": "மாத வாடகை", "f_deposit": "வைப்புத்தொகை", "f_deposit_months": "{n} மாத வாடகை",
    "f_dates": "தேதிகள்", "f_lock_in": "லாக்-இன்", "f_notice": "காலி செய்ய அறிவிப்பு",
    "f_notice_value": "நீங்கள்: {t} · வீட்டு உரிமையாளர்: {l}", "f_increase": "வாடகை உயர்வு",
    "f_renewal": "புதுப்பித்தல்", "renewal_automatic": "தானாகவே புதுப்பிக்கப்படும்",
    "renewal_by_mutual_consent": "இருவரும் சம்மதித்தால் மட்டுமே",
    "renewal_not_mentioned": "குறிப்பிடப்படவில்லை", "not_stated": "கூறப்படவில்லை", "days": "{n} நாட்கள்",
    "months": "{n} மாதங்கள்", "clauses": "ஒவ்வொரு விதியும", "filter_attention": "கவனம் தேவை",
    "filter_noting": "கவனிக்கத் தக்கவை", "filter_all": "அனைத்தும்",
    "cat_registration_duration": "காலம் மற்றும் பதிவு", "cat_security_deposit": "வைப்புத்தொகை",
    "cat_damage_wear_and_tear": "சேதம் மற்றும் நிலை", "cat_maintenance_repairs": "பழுதுபார்ப்பு",
    "cat_rent_and_charges": "வாடகை மற்றும் கட்டணம்", "cat_lock_in_termination": "வெளியேறுதல் மற்றும் அறிவிப்பு",
    "cat_eviction_default": "தவறுதல் மற்றும் வெளியேற்றம்", "cat_landlord_entry": "உரிமையாளரின் நுழைவு",
    "cat_other": "மற்றவை", "preamble": "தரப்புகள் மற்றும் சொத்து", "clause_n": "விதி {n}",
    "status_standard": "வழக்கமாகத் தெரிகிறது", "status_note": "தெளிவற்ற சொற்கள்",
    "what": "இது என்ன கூறுகிறது", "why": "இது ஏன் முக்கியம்", "ask": "வீட்டு உரிமையாளரிடம் கேள்",
    "based_on": "எதன் அடிப்படையில்", "reference_pattern": "நியாய முறை (சட்டம் அல்ல)",
    "verify": "சரிபார்க்க வேண்டும்", "read_law": "பிரிவைப் படி", "open_source": "அதிகாரப்பூர்வ மூலத்தைத் திற",
    "law_missing": "இந்தப் பிரிவின் உரை இன்னும் இந்தச் செயலியில் சேர்க்கப்படவில்லை.",
    "show_on_page": "பக்கத்தில் காட்டு", "vague_title": "தெளிவற்ற சொற்கள்",
    "manual_review": "தானாகச் சரிபார்க்க முடியவில்லை. இந்த விதியை நீங்களே படிக்கவும்.",
    "translated_note": "சரிபார்க்க இந்த ஒப்பந்தம் ஆங்கிலத்தில் மொழிபெயர்க்கப்பட்டது. மூல உரை காட்டப்பட்டுள்ளது.",
    "actions": "கையெழுத்திடும் முன்", "share_whatsapp": "கேள்விகளை WhatsApp‌இல் அனுப்பு",
    "copy_questions": "கேள்விகளை நகலெடு", "copied": "நகலெடுக்கப்பட்டது",
    "print_sheet": "கேள்வித் தாளை அச்சிடு", "ask_title": "உங்கள் ஒப்பந்தம் பற்றிக் கேள்",
    "ask_placeholder": "எடுத்துக்காட்டாக: வீட்டு உரிமையாளர் என் முழு வைப்புத்தொகையையும் வைத்துக்கொள்ள முடியுமா?",
    "ask_button": "கேள்", "cannot_tell": "இந்த ஒப்பந்தத்தில் இதற்கு விடை இல்லை", "correction": "திருத்தம்",
    "delete": "என் அறிக்கையை இப்போதே அழி", "deleted": "உங்கள் அறிக்கை அழிக்கப்பட்டது.",
    "new_check": "வேறு ஒப்பந்தத்தைச் சரிபார்",
    "translation_unavailable": "இந்த மடிக்கணினியில் {lang} மொழிபெயர்ப்பு அமைக்கப்படவில்லை, எனவே அறிக்கை ஆங்கிலத்தில் உள்ளது.",
    "footer": "இது தகவல், சட்ட ஆலோசனை அல்ல. இலவச சட்ட உதவி: மாவட்ட சட்டப் பணிகள் ஆணையம். சரிபார்ப்புக்குப் பிறகு உங்கள் கோப்புகள் அழிக்கப்படும்.",
    "close": "மூடு",
}

ML = {
    "app_name": "RentRight", "tagline": "ഒപ്പിടുന്നതിന് മുമ്പ് വാടക കരാർ പരിശോധിക്കുക.",
    "language": "ഭാഷ", "add_title": "കരാർ ചേർക്കുക", "take_photos": "പേജുകളുടെ ഫോട്ടോ എടുക്കുക",
    "choose_files": "PDF അല്ലെങ്കിൽ ഫോട്ടോകൾ തിരഞ്ഞെടുക്കുക", "paste_tab": "പകരം ടെക്സ്റ്റ് ഒട്ടിക്കുക",
    "paste_placeholder": "കരാറിന്റെ ടെക്സ്റ്റ് ഇവിടെ ഒട്ടിക്കുക", "pages_added": "{n} പേജുകൾ ചേർത്തു",
    "move_up": "മുകളിലേക്ക് നീക്കുക", "move_down": "താഴേക്ക് നീക്കുക", "remove": "നീക്കം ചെയ്യുക",
    "page": "പേജ് {n}", "questions_title": "മൂന്ന് ചെറിയ ചോദ്യങ്ങൾ",
    "questions_why": "വീടിന് ഏത് നിയമം ബാധകമാണെന്ന് ഇവ തീരുമാനിക്കുന്നു.", "q_rent": "പ്രതിമാസ വാടക (₹)",
    "q_rent_hint": "ശൂന്യമായി വിട്ടാൽ കരാറിൽ നിന്ന് വായിച്ചെടുക്കും.", "q_age": "കെട്ടിടം എത്ര പഴയതാണ്?",
    "age_new": "15 വർഷത്തിൽ താഴെ", "age_old": "15 വർഷമോ അതിൽ കൂടുതലോ", "age_unknown": "എനിക്കറിയില്ല",
    "q_area": "വീട് എവിടെയാണ്?", "area_bengaluru": "ബെംഗളൂരു",
    "area_other_corporation": "മറ്റൊരു നഗരം (മൈസൂരു, ഹുബ്ബള്ളി-ധാർവാഡ്, മംഗളൂരു…)",
    "area_city_municipal_council": "ചെറുപട്ടണം", "area_other": "മറ്റെവിടെയോ", "q_use": "ഇത് എന്തിനാണ്?",
    "use_residential": "താമസിക്കാൻ", "use_commercial": "കട അല്ലെങ്കിൽ ഓഫീസ്",
    "check": "കരാർ പരിശോധിക്കുക",
    "need_input": "ആദ്യം ഫോട്ടോകൾ, PDF ചേർക്കുക അല്ലെങ്കിൽ ടെക്സ്റ്റ് ഒട്ടിക്കുക.",
    "stage_reading_pages": "പേജുകൾ വായിക്കുന്നു", "stage_finding_clauses": "വ്യവസ്ഥകൾ കണ്ടെത്തുന്നു",
    "stage_checking_law": "നിയമവുമായി പരിശോധിക്കുന്നു", "stage_translating": "വിവർത്തനം ചെയ്യുന്നു",
    "working_note": "ലാപ്‌ടോപ്പിൽ ഇതിന് കുറച്ച് മിനിറ്റ് എടുക്കാം. ഈ പേജ് തുറന്നിടുക.",
    "failed": "പരിശോധന പൂർത്തിയായില്ല", "try_again": "വീണ്ടും തുടങ്ങുക",
    "summary_title": "ഞങ്ങൾ കണ്ടെത്തിയത്", "need_attention": "ശ്രദ്ധ വേണം",
    "worth_noting": "ശ്രദ്ധിക്കേണ്ടവ", "look_standard": "സാധാരണമായി തോന്നുന്നു",
    "vague_notes": "{n} അവ്യക്ത പദങ്ങൾ അടിവരയിട്ടു", "glance": "കരാർ ഒറ്റനോട്ടത്തിൽ",
    "f_rent": "പ്രതിമാസ വാടക", "f_deposit": "നിക്ഷേപം", "f_deposit_months": "{n} മാസത്തെ വാടക",
    "f_dates": "തീയതികൾ", "f_lock_in": "ലോക്ക്-ഇൻ", "f_notice": "ഒഴിയാനുള്ള നോട്ടീസ്",
    "f_notice_value": "നിങ്ങൾ: {t} · വീട്ടുടമ: {l}", "f_increase": "വാടക വർധന",
    "f_renewal": "പുതുക്കൽ", "renewal_automatic": "സ്വയം പുതുക്കപ്പെടും",
    "renewal_by_mutual_consent": "ഇരുവരും സമ്മതിച്ചാൽ മാത്രം", "renewal_not_mentioned": "പരാമർശിച്ചിട്ടില്ല",
    "not_stated": "പറഞ്ഞിട്ടില്ല", "days": "{n} ദിവസം", "months": "{n} മാസം",
    "clauses": "എല്ലാ വ്യവസ്ഥകളും", "filter_attention": "ശ്രദ്ധ വേണം", "filter_noting": "ശ്രദ്ധിക്കേണ്ടവ",
    "filter_all": "എല്ലാം", "cat_registration_duration": "കാലാവധിയും രജിസ്ട്രേഷനും",
    "cat_security_deposit": "നിക്ഷേപം", "cat_damage_wear_and_tear": "കേടുപാടും അവസ്ഥയും",
    "cat_maintenance_repairs": "അറ്റകുറ്റപ്പണി", "cat_rent_and_charges": "വാടകയും ചാർജുകളും",
    "cat_lock_in_termination": "ഒഴിയലും നോട്ടീസും", "cat_eviction_default": "വീഴ്ചയും ഒഴിപ്പിക്കലും",
    "cat_landlord_entry": "വീട്ടുടമയുടെ പ്രവേശനം", "cat_other": "മറ്റുള്ളവ",
    "preamble": "കക്ഷികളും സ്വത്തും", "clause_n": "വ്യവസ്ഥ {n}", "status_standard": "സാധാരണമായി തോന്നുന്നു",
    "status_note": "അവ്യക്ത പദങ്ങൾ", "what": "ഇത് എന്താണ് പറയുന്നത്", "why": "ഇത് എന്തുകൊണ്ട് പ്രധാനമാണ്",
    "ask": "വീട്ടുടമയോട് ചോദിക്കുക", "based_on": "എന്തിന്റെ അടിസ്ഥാനത്തിൽ",
    "reference_pattern": "നീതിയുടെ മാതൃക (നിയമമല്ല)", "verify": "പരിശോധിക്കേണ്ടത്",
    "read_law": "വകുപ്പ് വായിക്കുക", "open_source": "ഔദ്യോഗിക സ്രോതസ്സ് തുറക്കുക",
    "law_missing": "ഈ വകുപ്പിന്റെ വാചകം ഇതുവരെ ഈ ആപ്പിൽ ചേർത്തിട്ടില്ല.",
    "show_on_page": "പേജിൽ കാണിക്കുക", "vague_title": "അവ്യക്ത പദങ്ങൾ",
    "manual_review": "സ്വയമേവ പരിശോധിക്കാനായില്ല. ഈ വ്യവസ്ഥ നിങ്ങൾ തന്നെ വായിക്കുക.",
    "translated_note": "പരിശോധിക്കാൻ ഈ കരാർ ഇംഗ്ലീഷിലേക്ക് വിവർത്തനം ചെയ്തു. യഥാർഥ വാചകം കാണിച്ചിരിക്കുന്നു.",
    "actions": "ഒപ്പിടുന്നതിന് മുമ്പ്", "share_whatsapp": "ചോദ്യങ്ങൾ WhatsApp‌ൽ അയയ്ക്കുക",
    "copy_questions": "ചോദ്യങ്ങൾ പകർത്തുക", "copied": "പകർത്തി",
    "print_sheet": "ചോദ്യ ഷീറ്റ് പ്രിന്റ് ചെയ്യുക", "ask_title": "നിങ്ങളുടെ കരാറിനെക്കുറിച്ച് ചോദിക്കുക",
    "ask_placeholder": "ഉദാഹരണത്തിന്: വീട്ടുടമയ്ക്ക് എന്റെ മുഴുവൻ നിക്ഷേപവും വെച്ചുകൊള്ളാമോ?",
    "ask_button": "ചോദിക്കുക", "cannot_tell": "ഈ കരാറിൽ ഇതിന് ഉത്തരമില്ല", "correction": "തിരുത്ത്",
    "delete": "എന്റെ റിപ്പോർട്ട് ഇപ്പോൾ തന്നെ മായ്ക്കുക", "deleted": "നിങ്ങളുടെ റിപ്പോർട്ട് മായ്ച്ചു.",
    "new_check": "മറ്റൊരു കരാർ പരിശോധിക്കുക",
    "translation_unavailable": "ഈ ലാപ്‌ടോപ്പിൽ {lang} വിവർത്തനം സജ്ജമാക്കിയിട്ടില്ല, അതിനാൽ റിപ്പോർട്ട് ഇംഗ്ലീഷിലാണ്.",
    "footer": "ഇത് വിവരമാണ്, നിയമോപദേശമല്ല. സൗജന്യ നിയമ സഹായം: ജില്ലാ ലീഗൽ സർവീസസ് അതോറിറ്റി. പരിശോധനയ്ക്ക് ശേഷം നിങ്ങളുടെ ഫയലുകൾ മായ്ക്കപ്പെടും.",
    "close": "അടയ്ക്കുക",
}

LANGS = {"hi": ("Hindi", HI), "te": ("Telugu", TE), "ta": ("Tamil", TA), "ml": ("Malayalam", ML)}


def main() -> int:
    en = json.loads((WEB / "en.json").read_text(encoding="utf-8"))
    keys = [k for k in en if not k.startswith("_")]
    bad = False
    for code, (name, strings) in LANGS.items():
        missing = [k for k in keys if k not in strings]
        extra = [k for k in strings if k not in keys]
        for k in keys:
            if k in strings:
                want = {p.split("}")[0] for p in en[k].split("{")[1:]}
                got = {p.split("}")[0] for p in strings[k].split("{")[1:]}
                if want != got:
                    print(f"{code}.json: {k} placeholders {sorted(got)} should be {sorted(want)}")
                    bad = True
        if missing or extra:
            print(f"{code}.json: missing {missing}, extra {extra}")
            bad = True
            continue
        out = {"_review": REVIEW.format(name)} | {k: strings[k] for k in keys}
        (WEB / f"{code}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{code}.json: {len(keys)} strings")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
