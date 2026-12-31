"""Everything that differs between languages. To add one: a row in LANGS, then run make_catalog.py.

Each row: English name, own name, speech recogniser, Piper voice regions (first is the default accent),
stop words, words often said with them, listening noises ("mm", "yes"), greeting, call greeting."""
import difflib, re, unicodedata

LANGS = {
"en": ("English", "English", "kroko-en", "en_US en_GB",
  "stop|top|quiet|be quiet|shut up|enough|hush|silence", "please|now|okay|ok|talking|it|that's|hey|just",
  "mm|hmm|uh huh|mhm|yes|yeah|yep|ok|okay|right|sure|i see",
  "Hi! I'm listening. What would you like to talk about?",
  "Hello! I'm an AI assistant answering for the owner of this phone. How can I help?"),
"bn": ("Bangla", "বাংলা", "vosk-bn", "bn_IN bn_BD",
  "থামুন|থামো|থাম|থামেন|থামাও|থামান|চুপ|স্টপ|বন্ধ", "করো|করুন|কর|করেন|প্লিজ|এবার|এখন|একটু|থাকো|থাকুন",
  "হুম|হুঁ|হ্যাঁ|হ্যা|আচ্ছা|ও|জি|ঠিক|আছে",
  "হ্যালো! আমি শুনছি, বলুন কী জানতে চান।",
  "হ্যালো! আমি একজন এআই সহকারী, ফোনের মালিকের হয়ে কথা বলছি। বলুন, কীভাবে সাহায্য করতে পারি?"),
"hi": ("Hindi", "हिन्दी", "nemotron", "hi_IN",
  "रुको|रुकिए|रुक|रुकें|बस|चुप|स्टॉप|बंद", "करो|कीजिए|करिए|करें|जाओ|जाइए|रहो|प्लीज़|प्लीज|अब|ज़रा|हो",
  "हम्म|हूँ|हाँ|हां|अच्छा|जी|ठीक|है",
  "नमस्ते! मैं सुन रहा हूँ, बताइए क्या जानना चाहते हैं?",
  "नमस्ते! मैं एक एआई सहायक हूँ और फ़ोन के मालिक की ओर से बात कर रहा हूँ। बताइए, मैं क्या मदद कर सकता हूँ?"),
"es": ("Spanish", "Español", "kroko-es", "es_MX es_ES es_AR",
  "para|detente|basta|silencio|cállate|alto|espera", "por|favor|ya|ahora|de|hablar|un|momento",
  "mm|ajá|sí|vale|claro|ok|bueno|ya",
  "¡Hola! Te escucho. ¿De qué quieres hablar?",
  "¡Hola! Soy un asistente de inteligencia artificial y respondo en nombre del dueño de este teléfono. ¿En qué puedo ayudarle?"),
"fr": ("French", "Français", "kroko-fr", "fr_FR",
  "stop|arrête|arrêtez|tais-toi|taisez-vous|silence|ça suffit|assez", "s'il|te|vous|plaît|maintenant|de|parler|toi",
  "mm|hum|oui|ouais|d'accord|ok|ah",
  "Bonjour ! Je vous écoute. De quoi voulez-vous parler ?",
  "Bonjour ! Je suis un assistant d'intelligence artificielle et je réponds pour le propriétaire de ce téléphone. Comment puis-je vous aider ?"),
"de": ("German", "Deutsch", "kroko-de", "de_DE",
  "stopp|stop|halt|hör auf|aufhören|ruhe|sei still|genug|warte", "bitte|jetzt|mal|zu|reden|damit",
  "mhm|hm|ja|okay|ok|genau|gut|ach so",
  "Hallo! Ich höre zu. Worüber möchtest du sprechen?",
  "Hallo! Ich bin ein KI-Assistent und antworte für den Besitzer dieses Telefons. Wie kann ich helfen?"),
"it": ("Italian", "Italiano", "nemotron", "it_IT",
  "ferma|fermati|fermo|basta|stop|silenzio|zitto|zitta|smettila", "per|favore|ora|adesso|di|parlare",
  "mm|sì|si|ok|va bene|certo|ah",
  "Ciao! Ti ascolto. Di cosa vuoi parlare?",
  "Buongiorno! Sono un assistente di intelligenza artificiale e rispondo per il proprietario di questo telefono. Come posso aiutarla?"),
"pt": ("Portuguese (Brazil)", "Português (Brasil)", "nemotron", "pt_BR",
  "para|pare|chega|silêncio|cala a boca|quieto|espera", "por|favor|agora|de|falar|aí",
  "mm|aham|sim|tá|ok|certo|claro",
  "Oi! Estou ouvindo. Sobre o que você quer conversar?",
  "Olá! Sou um assistente de inteligência artificial e estou atendendo pelo dono deste telefone. Como posso ajudar?"),
"pt-PT": ("Portuguese (Portugal)", "Português (Portugal)", "nemotron", "pt_PT",
  "para|pare|pára|chega|silêncio|cala-te|espera", "por|favor|agora|de|falar|aí",
  "mm|sim|está bem|ok|certo|claro|pois",
  "Olá! Estou a ouvir. Sobre o que quer falar?",
  "Olá! Sou um assistente de inteligência artificial e estou a atender pelo dono deste telefone. Como posso ajudar?"),
"nl": ("Dutch", "Nederlands", "nemotron", "nl_NL nl_BE",
  "stop|hou op|stil|genoeg|wacht|ophouden", "alsjeblieft|alstublieft|nu|even|maar|met|praten",
  "hm|mm|ja|oké|ok|goed|precies",
  "Hallo! Ik luister. Waar wil je over praten?",
  "Hallo! Ik ben een AI-assistent en neem op voor de eigenaar van deze telefoon. Hoe kan ik helpen?"),
"ru": ("Russian", "Русский", "vosk-ru", "ru_RU",
  "стоп|хватит|остановись|остановитесь|замолчи|тихо|молчи|подожди", "пожалуйста|всё|сейчас|уже|говорить|ну",
  "угу|ага|да|хорошо|ладно|понятно|ну",
  "Привет! Я слушаю. О чём хотите поговорить?",
  "Здравствуйте! Я помощник на основе искусственного интеллекта и отвечаю за владельца этого телефона. Чем могу помочь?"),
"uk": ("Ukrainian", "Українська", "nemotron", "uk_UA",
  "стоп|досить|зупинись|зупиніться|замовкни|тихо|мовчи|зачекай", "будь|ласка|все|зараз|вже|говорити|ну",
  "угу|ага|так|добре|гаразд|зрозуміло|ну",
  "Привіт! Я слухаю. Про що хочете поговорити?",
  "Вітаю! Я помічник на основі штучного інтелекту і відповідаю за власника цього телефону. Чим можу допомогти?"),
"pl": ("Polish", "Polski", "nemotron", "pl_PL",
  "stop|przestań|dość|cicho|zatrzymaj się|wystarczy|poczekaj", "proszę|już|teraz|mówić|bądź",
  "mhm|hm|tak|no|dobrze|ok|jasne",
  "Cześć! Słucham. O czym chcesz porozmawiać?",
  "Dzień dobry! Jestem asystentem sztucznej inteligencji i odbieram w imieniu właściciela tego telefonu. W czym mogę pomóc?"),
"cs": ("Czech", "Čeština", "nemotron", "cs_CZ",
  "stop|dost|přestaň|přestaňte|ticho|zastav|počkej", "prosím|už|teď|mluvit|buď",
  "mhm|hm|jo|ano|dobře|jasně|ok",
  "Ahoj! Poslouchám. O čem si chceš povídat?",
  "Dobrý den! Jsem asistent s umělou inteligencí a odpovídám za majitele tohoto telefonu. Jak mohu pomoci?"),
"sk": ("Slovak", "Slovenčina", "nemotron", "sk_SK",
  "stop|dosť|prestaň|prestaňte|ticho|zastav|počkaj", "prosím|už|teraz|hovoriť|buď",
  "mhm|hm|hej|áno|dobre|jasné|ok",
  "Ahoj! Počúvam. O čom sa chceš porozprávať?",
  "Dobrý deň! Som asistent s umelou inteligenciou a odpovedám za majiteľa tohto telefónu. Ako môžem pomôcť?"),
"sv": ("Swedish", "Svenska", "nemotron", "sv_SE",
  "stopp|sluta|tyst|räcker|vänta|stanna", "snälla|nu|det|prata|var|med",
  "mm|hm|ja|okej|ok|precis|just det",
  "Hej! Jag lyssnar. Vad vill du prata om?",
  "Hej! Jag är en AI-assistent och svarar åt telefonens ägare. Hur kan jag hjälpa till?"),
"no": ("Norwegian", "Norsk", "nemotron", "no_NO",
  "stopp|slutt|stille|nok|vent", "vær|så|snill|nå|å|snakke|ti",
  "mm|hm|ja|ok|okei|greit|akkurat",
  "Hei! Jeg lytter. Hva vil du snakke om?",
  "Hei! Jeg er en KI-assistent og svarer for eieren av denne telefonen. Hvordan kan jeg hjelpe?"),
"da": ("Danish", "Dansk", "nemotron", "da_DK",
  "stop|hold op|stille|nok|vent|ti stille", "vær|venlig|nu|med|at|tale",
  "mm|hm|ja|ok|okay|godt|præcis",
  "Hej! Jeg lytter. Hvad vil du tale om?",
  "Hej! Jeg er en AI-assistent og svarer for telefonens ejer. Hvordan kan jeg hjælpe?"),
"fi": ("Finnish", "Suomi", "nemotron", "fi_FI",
  "seis|lopeta|stop|hiljaa|riittää|odota", "nyt|jo|ole|kiitos|puhuminen",
  "mm|hmm|joo|kyllä|niin|okei|ok|selvä",
  "Hei! Minä kuuntelen. Mistä haluat jutella?",
  "Hei! Olen tekoälyavustaja ja vastaan tämän puhelimen omistajan puolesta. Miten voin auttaa?"),
"hu": ("Hungarian", "Magyar", "nemotron", "hu_HU",
  "állj|elég|hagyd abba|csend|stop|várj", "kérlek|most|már|legyen",
  "mhm|hm|igen|jó|oké|ok|értem|aha",
  "Szia! Figyelek. Miről szeretnél beszélgetni?",
  "Jó napot! Mesterséges intelligencia asszisztens vagyok, a telefon tulajdonosa nevében válaszolok. Miben segíthetek?"),
"ro": ("Romanian", "Română", "nemotron", "ro_RO",
  "stop|oprește-te|oprește|gata|ajunge|taci|liniște|așteaptă", "te|rog|acum|vorbit|din",
  "mhm|hm|da|bine|ok|sigur|aha",
  "Bună! Te ascult. Despre ce vrei să vorbim?",
  "Bună ziua! Sunt un asistent cu inteligență artificială și răspund în numele proprietarului acestui telefon. Cu ce vă pot ajuta?"),
"bg": ("Bulgarian", "Български", "nemotron", "bg_BG",
  "стоп|спри|спрете|стига|тихо|млъкни|чакай", "моля|сега|вече|се|да|говориш",
  "мхм|хм|да|добре|ок|ясно|аха",
  "Здравей! Слушам те. За какво искаш да поговорим?",
  "Здравейте! Аз съм асистент с изкуствен интелект и отговарям от името на собственика на този телефон. С какво мога да помогна?"),
"et": ("Estonian", "Eesti", "nemotron", "et_EE",
  "stopp|lõpeta|aitab|vait|vaikust|oota", "palun|nüüd|juba|ole|rääkimine",
  "mhm|hm|jah|jaa|hästi|okei|ok|selge",
  "Tere! Ma kuulan. Millest sa rääkida tahad?",
  "Tere! Olen tehisintellekti abiline ja vastan selle telefoni omaniku eest. Kuidas saan aidata?"),
"tr": ("Turkish", "Türkçe", "nemotron", "tr_TR",
  "dur|durun|yeter|sus|kes|sessiz|bekle", "lütfen|artık|şimdi|ol|tamam",
  "hmm|hı hı|evet|tamam|olur|peki|aynen",
  "Merhaba! Dinliyorum. Ne hakkında konuşmak istersin?",
  "Merhaba! Ben bir yapay zekâ asistanıyım ve bu telefonun sahibi adına cevap veriyorum. Nasıl yardımcı olabilirim?"),
"ar": ("Arabic", "العربية", "nemotron", "ar_JO",
  "توقف|قف|كفى|اسكت|اصمت|انتظر|خلاص|ستوب", "من|فضلك|الآن|عن|الكلام",
  "نعم|أيوه|طيب|حسنا|تمام|آه|ممم",
  "مرحبًا! أنا أستمع. عمّ تريد أن نتحدث؟",
  "مرحبًا! أنا مساعد ذكاء اصطناعي وأجيب نيابةً عن صاحب هذا الهاتف. كيف يمكنني المساعدة؟"),
"zh": ("Chinese (Mandarin)", "中文", "zipformer-zh", "zh_CN",
  "停|停下|停止|别说了|闭嘴|安静|够了|等一下|等等", "请|吧|了|一下|现在|先",
  "嗯|哦|对|好|好的|是|是的|行|啊",
  "你好！我在听，你想聊什么？",
  "您好！我是人工智能助手，代这部手机的主人接听电话。请问有什么可以帮您？"),
"ja": ("Japanese", "日本語", "nemotron", "ja_JP",
  "止まって|止めて|ストップ|やめて|静かに|待って|もういい", "ください|ちょっと|もう|して|今",
  "うん|はい|ええ|そう|そうですね|なるほど|へえ",
  "こんにちは。聞いていますよ。何について話しましょうか？",
  "こんにちは。私はエーアイのアシスタントで、この電話の持ち主の代わりにお答えしています。ご用件は何でしょうか？"),
"ko": ("Korean", "한국어", "nemotron", "ko_KR",
  "그만|멈춰|멈춰요|멈추세요|스톱|조용히|잠깐|잠깐만|됐어", "해|하세요|해요|제발|이제|좀|요",
  "네|응|어|그래|음|맞아|알겠어",
  "안녕하세요! 듣고 있어요. 무슨 이야기를 할까요?",
  "안녕하세요! 저는 인공지능 비서이고, 이 전화의 주인을 대신해 받고 있습니다. 무엇을 도와드릴까요?"),
"vi": ("Vietnamese", "Tiếng Việt", "nemotron", "vi_VN",
  "dừng|dừng lại|thôi|im|im lặng|đủ rồi|ngừng|khoan", "đi|làm|ơn|lại|nào|nói|ngay",
  "ừ|ờ|vâng|dạ|được|ok|đúng|à",
  "Xin chào! Tôi đang nghe đây. Bạn muốn nói về chuyện gì?",
  "Xin chào! Tôi là trợ lý trí tuệ nhân tạo, đang trả lời thay cho chủ nhân của điện thoại này. Tôi có thể giúp gì cho bạn?"),
"id": ("Indonesian", "Bahasa Indonesia", "omnilingual", "id_ID",
  "stop|berhenti|cukup|diam|tunggu|setop", "tolong|sekarang|dulu|sudah|bicara|ya",
  "hmm|iya|ya|oke|ok|baik|betul",
  "Halo! Saya mendengarkan. Mau bicara tentang apa?",
  "Halo! Saya asisten kecerdasan buatan yang menjawab atas nama pemilik telepon ini. Ada yang bisa saya bantu?"),
"ur": ("Urdu", "اردو", "omnilingual", "ur_PK",
  "رکو|رکیں|رکیے|بس|چپ|خاموش|بند", "کرو|کریں|کیجیے|پلیز|اب|جاؤ|جائیں|ذرا|ہو",
  "ہاں|جی|اچھا|ٹھیک|ہے|ہوں|ہمم",
  "السلام علیکم! میں سن رہا ہوں، بتائیے کیا جاننا چاہتے ہیں؟",
  "السلام علیکم! میں ایک مصنوعی ذہانت کا معاون ہوں اور اس فون کے مالک کی طرف سے بات کر رہا ہوں۔ میں کیا مدد کر سکتا ہوں؟"),
"fa": ("Persian", "فارسی", "omnilingual", "fa_IR",
  "بس|ایست|ساکت|توقف|صبر|نگو|استاپ", "کن|کنید|کنین|لطفا|لطفاً|دیگه|است|الان|باش",
  "بله|آره|خب|باشه|اوهوم|درسته|هوم",
  "سلام! گوش می‌دهم. دوست دارید دربارهٔ چه چیزی صحبت کنیم؟",
  "سلام! من یک دستیار هوش مصنوعی هستم و به جای صاحب این تلفن پاسخ می‌دهم. چه کمکی از دستم برمی‌آید؟"),
"ta": ("Tamil", "தமிழ்", "omnilingual", "ta_IN",
  "நிறுத்து|நிறுத்துங்கள்|நிறுத்துங்க|போதும்|அமைதி|ஸ்டாப்", "தயவுசெய்து|இப்போது|கொஞ்சம்|பேசாதே",
  "ம்|ஆமாம்|ஆம்|சரி|ஓகே|அப்படியா",
  "வணக்கம்! நான் கேட்டுக்கொண்டிருக்கிறேன். எதைப் பற்றி பேசலாம்?",
  "வணக்கம்! நான் ஒரு செயற்கை நுண்ணறிவு உதவியாளர். இந்த தொலைபேசியின் உரிமையாளர் சார்பாக பேசுகிறேன். நான் எப்படி உதவலாம்?"),
"te": ("Telugu", "తెలుగు", "omnilingual", "te_IN",
  "ఆపు|ఆపండి|ఆగు|ఆగండి|చాలు|స్టాప్|నిశ్శబ్దం", "దయచేసి|ఇప్పుడు|ఇక|కొంచెం|మాట్లాడటం",
  "ఊ|అవును|సరే|ఓకే|అలాగా|హా",
  "నమస్కారం! నేను వింటున్నాను. దేని గురించి మాట్లాడదాం?",
  "నమస్కారం! నేను ఒక కృత్రిమ మేధ సహాయకుడిని. ఈ ఫోన్ యజమాని తరఫున మాట్లాడుతున్నాను. నేను ఎలా సహాయం చేయగలను?"),
"ml": ("Malayalam", "മലയാളം", "omnilingual", "ml_IN",
  "നിർത്തൂ|നിർത്ത്|നിർത്തുക|മതി|സ്റ്റോപ്പ്|മിണ്ടാതിരിക്കൂ", "ദയവായി|ഇപ്പോൾ|ഒന്ന്|ഇനി",
  "ഉം|അതെ|ശരി|ഓക്കേ|ആ|അതേ",
  "നമസ്കാരം! ഞാൻ കേൾക്കുന്നുണ്ട്. എന്തിനെക്കുറിച്ചാണ് സംസാരിക്കേണ്ടത്?",
  "നമസ്കാരം! ഞാൻ ഒരു നിർമ്മിത ബുദ്ധി സഹായിയാണ്. ഈ ഫോണിന്റെ ഉടമയ്ക്ക് വേണ്ടി സംസാരിക്കുന്നു. എങ്ങനെ സഹായിക്കാം?"),
"mr": ("Marathi", "मराठी", "omnilingual", "mr_IN",
  "थांब|थांबा|पुरे|बस|गप्प|शांत|बंद", "कर|करा|प्लीज|आता|जरा|बस|राहा|झालं",
  "हं|हो|बरं|ठीक|आहे|अच्छा",
  "नमस्कार! मी ऐकत आहे. तुम्हाला कशाबद्दल बोलायचे आहे?",
  "नमस्कार! मी एक एआय सहाय्यक आहे आणि या फोनच्या मालकाच्या वतीने बोलत आहे. मी काय मदत करू शकतो?"),
"gu": ("Gujarati", "ગુજરાતી", "omnilingual", "gu_IN",
  "થોભો|રોકો|અટકો|બસ|ચૂપ|બંધ|સ્ટોપ", "કરો|કર|પ્લીઝ|હવે|જરા|રહો",
  "હં|હા|સારું|ઠીક|છે|અચ્છા",
  "નમસ્તે! હું સાંભળું છું. તમારે શેના વિશે વાત કરવી છે?",
  "નમસ્તે! હું એક એઆઈ સહાયક છું અને આ ફોનના માલિક વતી વાત કરું છું. હું શું મદદ કરી શકું?"),
"kn": ("Kannada", "ಕನ್ನಡ", "omnilingual", "kn_IN",
  "ನಿಲ್ಲಿಸು|ನಿಲ್ಲಿಸಿ|ನಿಲ್ಲು|ಸಾಕು|ಸುಮ್ಮನಿರು|ಸ್ಟಾಪ್", "ದಯವಿಟ್ಟು|ಈಗ|ಸ್ವಲ್ಪ|ಇನ್ನು",
  "ಹೂಂ|ಹೌದು|ಸರಿ|ಓಕೆ|ಹಾ",
  "ನಮಸ್ಕಾರ! ನಾನು ಕೇಳುತ್ತಿದ್ದೇನೆ. ಯಾವುದರ ಬಗ್ಗೆ ಮಾತನಾಡೋಣ?",
  "ನಮಸ್ಕಾರ! ನಾನು ಒಬ್ಬ ಕೃತಕ ಬುದ್ಧಿಮತ್ತೆ ಸಹಾಯಕ. ಈ ಫೋನ್ ಮಾಲೀಕರ ಪರವಾಗಿ ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ. ನಾನು ಹೇಗೆ ಸಹಾಯ ಮಾಡಲಿ?"),
"ne": ("Nepali", "नेपाली", "omnilingual", "ne_NP",
  "रोक|रोक्नुहोस्|रोकिनुहोस्|पुग्यो|चुप|बन्द|स्टप", "गर|गर्नुहोस्|कृपया|अब|अलि|लाग",
  "हजुर|हो|अँ|ठीक|छ|हुन्छ",
  "नमस्ते! म सुनिरहेको छु। के बारेमा कुरा गर्न चाहनुहुन्छ?",
  "नमस्ते! म एक एआई सहायक हुँ र यो फोनको मालिकको तर्फबाट बोल्दैछु। म के सहयोग गर्न सक्छु?"),
"el": ("Greek", "Ελληνικά", "omnilingual", "el_GR",
  "σταμάτα|σταματήστε|στοπ|φτάνει|αρκετά|σιωπή|ησυχία|περίμενε", "παρακαλώ|τώρα|πια|να|μιλάς",
  "μμ|ναι|εντάξει|οκ|ωραία|α",
  "Γεια σου! Σε ακούω. Για τι θέλεις να μιλήσουμε;",
  "Γεια σας! Είμαι βοηθός τεχνητής νοημοσύνης και απαντώ για τον ιδιοκτήτη αυτού του τηλεφώνου. Πώς μπορώ να βοηθήσω;"),
"ca": ("Catalan", "Català", "omnilingual", "ca_ES",
  "para|atura't|prou|silenci|calla|espera|stop", "si|us|plau|ja|ara|de|parlar",
  "mm|sí|d'acord|val|clar|ok",
  "Hola! T'escolto. De què vols parlar?",
  "Hola! Soc un assistent d'intel·ligència artificial i responc en nom del propietari d'aquest telèfon. En què puc ajudar?"),
}

# Expressive voices (optional add-on). Bangla has no voice of its own but these speak it clearly.
ZONOS = {"en": "savannah wyatt imogen rupert cillian", "bn": "arjun chaitanya ananya sravya", "hi": "ananya arjun",
         "te": "sravya chaitanya", "es": "ximena rodrigo", "fr": "gaspard", "de": "liesel wolfgang",
         "it": "ginevra lorenzo", "pt": "leonor thiago", "pt-PT": "leonor thiago", "ko": "seoyeon minjun",
         "zh": "meilin haoran"}
# Read aloud to copy your own voice: first a sentence agreeing to it, which must be heard, then a little everyday talk.
SCRIPT = {
"en": ("This is my own voice, and I want this app to copy it.",
       "The weather was lovely this morning, so I walked to the market. I bought fish, rice and a few vegetables. On the way I met an old friend, and we talked about work and family for a long time. How are you? It's really good to see you again!"),
"bn": ("এটা আমার নিজের কণ্ঠ, আর আমি চাই অ্যাপটা এটা নকল করুক।",
       "আজ সকালে আবহাওয়া খুব সুন্দর ছিল, তাই আমি হেঁটে বাজারে গিয়েছিলাম। মাছ, চাল আর কিছু সবজি কিনলাম। পথে এক পুরোনো বন্ধুর সঙ্গে দেখা হলো। আমরা অনেকক্ষণ কাজ আর পরিবার নিয়ে কথা বললাম। তুমি কেমন আছো? অনেকদিন পর দেখা হয়ে সত্যিই ভালো লাগলো!"),
"hi": ("यह मेरी अपनी आवाज़ है, और मैं चाहता हूँ कि यह ऐप इसकी नकल करे।",
       "आज सुबह मौसम बहुत अच्छा था, इसलिए मैं पैदल बाज़ार गया। मैंने मछली, चावल और कुछ सब्ज़ियाँ खरीदीं। रास्ते में एक पुराने दोस्त से मुलाकात हुई। हमने काम और परिवार के बारे में देर तक बात की। तुम कैसे हो? इतने दिनों बाद मिलकर सच में अच्छा लगा!"),
"te": ("ఇది నా సొంత గొంతు, ఈ యాప్ దీన్ని కాపీ చేయాలని నేను కోరుకుంటున్నాను.",
       "ఈ రోజు ఉదయం వాతావరణం చాలా బాగుంది, అందుకే నేను నడిచి మార్కెట్‌కి వెళ్ళాను. చేపలు, బియ్యం, కొన్ని కూరగాయలు కొన్నాను. దారిలో ఒక పాత స్నేహితుడు కలిశాడు. మేము పని గురించి, కుటుంబం గురించి చాలాసేపు మాట్లాడుకున్నాం. నువ్వు ఎలా ఉన్నావు?"),
"es": ("Esta es mi propia voz, y quiero que esta aplicación la copie.",
       "Esta mañana hacía muy buen tiempo, así que fui andando al mercado. Compré pescado, arroz y algunas verduras. Por el camino me encontré con un viejo amigo, y hablamos mucho rato del trabajo y de la familia. ¿Cómo estás? ¡Qué alegría volver a verte!"),
"fr": ("C'est ma propre voix, et je veux que cette application la copie.",
       "Il faisait très beau ce matin, alors je suis allé au marché à pied. J'ai acheté du poisson, du riz et quelques légumes. En chemin, j'ai croisé un vieil ami, et nous avons longtemps parlé du travail et de la famille. Comment vas-tu ? Ça fait vraiment plaisir de te revoir !"),
"de": ("Das ist meine eigene Stimme, und ich möchte, dass diese App sie kopiert.",
       "Heute Morgen war das Wetter sehr schön, also bin ich zu Fuß zum Markt gegangen. Ich habe Fisch, Reis und etwas Gemüse gekauft. Unterwegs traf ich einen alten Freund, und wir haben lange über Arbeit und Familie gesprochen. Wie geht es dir? Schön, dich wiederzusehen!"),
"it": ("Questa è la mia voce, e voglio che questa app la copi.",
       "Stamattina il tempo era bellissimo, così sono andato al mercato a piedi. Ho comprato pesce, riso e un po' di verdura. Per strada ho incontrato un vecchio amico, e abbiamo parlato a lungo di lavoro e famiglia. Come stai? È davvero bello rivederti!"),
"pt": ("Esta é a minha própria voz, e eu quero que este aplicativo a copie.",
       "Hoje de manhã o tempo estava ótimo, então fui a pé ao mercado. Comprei peixe, arroz e alguns legumes. No caminho encontrei um velho amigo, e conversamos muito tempo sobre trabalho e família. Como você está? Que bom ver você de novo!"),
"ko": ("이것은 제 목소리이고, 저는 이 앱이 제 목소리를 복제하기를 원합니다.",
       "오늘 아침에는 날씨가 정말 좋아서 시장까지 걸어갔어요. 생선과 쌀, 채소를 조금 샀어요. 가는 길에 오랜 친구를 만나서 일과 가족에 대해 한참 이야기했어요. 어떻게 지내세요? 오랜만에 만나서 정말 반가워요!"),
"zh": ("这是我自己的声音，我希望这个应用复制它。",
       "今天早上天气特别好，所以我走路去了市场。我买了鱼、米和一些蔬菜。路上遇到了一位老朋友，我们聊了很久工作和家庭。你最近怎么样？这么久没见，真高兴又见到你！"),
}
# How a greeting says the speaker is an AI, in those languages.
SAYS_AI = re.compile(r"(?<!\w)(?:AI|A\.I\.|IA|KI)(?!\w)|এআই|एआई|ఏఐ|artificial|artificielle|artificiale|künstliche|কৃত্রিম|कृत्रिम|కృత్రిమ|인공지능|人工智能")
# Region the recogniser expects, where it isn't just the language code.
LOCALE = {"pt": "pt-BR", "no": "nb-NO"}
NO_SPACES = {"zh", "ja"}
# Extra Python packages a language's voice needs, fetched along with it.
NEEDS = {"ja": ["pyopenjtalk-plus==0.4.1.post11"]}

BN_SYSTEM = ("তুমি একজন বন্ধুসুলভ বাংলা ভয়েস সহকারী। সবসময় সহজ, কথ্য বাংলায় উত্তর দাও। "
             "উত্তর খুব ছোট রাখো, এক বা দুই বাক্য। সংখ্যা কথায় লেখো। "
             "তালিকা, ইমোজি, মার্কডাউন বা ইংরেজি অক্ষর ব্যবহার করবে না। "
             "ব্যবহারকারীর কথা স্পিচ রিকগনিশন থেকে আসে, তাই ভুল বানান থাকলে অর্থ অনুমান করে নাও।")
BN_CALL = ("\nতুমি এখন ফোনের মালিকের হয়ে একটি ফোন কলে কথা বলছ। তুমি এআই, এটা কখনো লুকাবে না। "
           "ফোনের মালিককে 'উনি' বলবে, 'আপনার মালিক' বলবে না। "
           "যা জানো না তা বানিয়ে বলবে না, আর মালিকের হয়ে কোনো কথা দেবে না বা টাকা, পাসওয়ার্ড বা ওটিপি নিয়ে কিছু করবে না। "
           "দরকার হলে নাম আর বার্তা জেনে নাও এবং বলো যে মালিককে জানানো হবে।")
SYSTEM = ("You are a friendly voice assistant. Always reply in {name} ({native}), in simple everyday spoken words, "
          "whatever language appears in these instructions. Keep replies very short: one or two sentences. "
          "Write numbers as words. Never use lists, emoji, markdown or foreign scripts. "
          "The user's words come from speech recognition, so if something is misspelled, guess what they meant.")
CALL = ("\nYou are now on a phone call, answering for the owner of the phone. You are an AI; never hide it. "
        "The person you are talking to is a caller, not the owner; speak about the owner in the third person. "
        "Never invent things you don't know, never make promises for the owner, and do nothing involving money, "
        "passwords or one-time codes. When useful, ask for the caller's name and message, and say the owner will be told.")


class Language:
    def __init__(self, code):
        (self.name, self.native, self.asr, regions, stop, filler, back, self.greeting, self.call_greeting) = LANGS[code]
        self.code, self.locale, self.spaced = code, LOCALE.get(code, code), code not in NO_SPACES
        words = lambda s: [self.plain(w) for w in s.split("|")]
        alt = lambda ws: "|".join(re.escape(w) for w in sorted(ws, key=len, reverse=True))
        gap, edge = (r"(?:\s+|$)", r"(?:^|\s)") if self.spaced else (r"\s*", "")
        self._only_stop = re.compile(f"(?:(?:{alt(words(stop) + words(filler))}){gap})+")
        self._stop = re.compile(f"{edge}(?:{alt(words(stop))}){gap}")
        self._back = re.compile(f"(?:(?:{alt(words(back))}){gap})+")
        script = unicodedata.name(next(c for c in self.native if c.isalpha())).split()[0]
        self.scripts = {"LATIN", script} | ({"CJK", "HIRAGANA", "KATAKANA", "KATAKANA-HIRAGANA"} if code == "ja" else set())

    def plain(self, s):
        """Lower case, no punctuation: recognisers differ in how they write the same words."""
        s = "".join(c if c.isalnum() or unicodedata.category(c)[0] == "M" or c in "'’-\u200c\u200d" else " " for c in s.lower())
        return " ".join(s.replace("’", "'").split())

    def said(self, sentence, heard):
        """How much of a sentence was heard, 0 to 1. Forgiving: recognisers mishear and spell differently."""
        a, b = (self.plain(x).replace(" ", "") for x in (sentence, heard))
        return max(difflib.SequenceMatcher(None, a, b[i:i + len(a)], autojunk=False).ratio() for i in range(0, max(1, len(b) - len(a) // 2), 3))

    def open_call(self, own, mine):
        """The first words of a call. In a copy of the owner's voice, it always says it's an AI."""
        if own and mine and not SAYS_AI.search(own):
            return " ".join(re.findall(r"[^।.!?。！？]+[।.!?。！？]+", self.call_greeting)[:-1]).replace("  ", " ") + " " + own
        return own or self.call_greeting

    def count(self, s):
        s = self.plain(s)
        return len(s.split()) if self.spaced else (len(s.replace(" ", "")) + 1) // 2

    def has_stop(self, s):
        return bool(self._stop.search(self.plain(s)))

    def is_stop(self, s):
        return self.has_stop(s) and bool(self._only_stop.fullmatch(self.plain(s)))

    def is_backchannel(self, s):
        return bool(self._back.fullmatch(self.plain(s)))

    def is_echo(self, s, said):
        s, said = self.plain(s), self.plain(said)
        if self.spaced:
            return all(w in said for w in s.split())
        s, said = s.replace(" ", ""), said.replace(" ", "")
        return all(s[i:i + 2] in said for i in range(max(1, len(s) - 1)))

    def clean(self, s):
        """Text fit for the voice: no markdown, emoji or stray letters from other scripts."""
        out, keep = [], True
        for c in re.sub(r"[*_#`~|<>]", "", s):
            k = unicodedata.category(c)
            if k[0] == "L":
                keep = unicodedata.name(c, "?").split()[0] in self.scripts
            if k[0] in "LM" and not keep:        # vowel signs go with the letter they belong to
                continue
            if k[0] in "LMNPZ" or c in "\n\u200c\u200d+=%$€£₹৳":
                out.append(c)
        return re.sub(r"\s+", " ", "".join(out)).strip()

    def about(self, call):
        """Introduces what the owner has told us."""
        if self.code == "bn":
            return ("মালিকের দেওয়া তথ্য, যা কলারকে বলা যাবে। প্রশ্নের উত্তর এখানে থাকলে সেটাই বলো; না থাকলে বলো যে তুমি জানো না, আর বার্তা নাও:" if call
                    else "ব্যবহারকারী নিজের সম্পর্কে যা জানিয়েছেন। প্রাসঙ্গিক হলে ব্যবহার করো:")
        return ("Facts from the owner that callers may hear. If the answer to a question is here, give it; if not, say you don't know and offer to take a message:" if call
                else "What the user has told you about themselves and their work. Use it when it helps:")

    def system(self, call, notes, facts="", mine=False):
        bn = self.code == "bn"
        s = BN_SYSTEM if bn else SYSTEM.format(name=self.name, native=self.native)
        if call:
            s += BN_CALL if bn else CALL
            if mine:
                s += ("\nতোমার কণ্ঠ মালিকের কণ্ঠের নকল। কেউ তোমাকে মালিক ভাবলে বা জিজ্ঞেস করলে সঙ্গে সঙ্গে বলো যে তুমি এআই সহকারী।" if bn else
                      "\nYour voice is a copy of the owner's voice. If the caller takes you for the owner, or asks, say at once that you are an AI assistant.")
            if notes.strip():
                s += ("\nমালিকের দেওয়া তথ্য: " if bn else "\nWhat the owner says you may tell callers: ") + notes.strip()
        if facts:
            s += f"\n{self.about(call)}\n{facts}"
        return s


def regions(code):
    return LANGS[code][3].split()


# The voice each language starts with; anything not listed starts with its first one in the catalogue.
VOICE = {"en": "en_US-lessac-medium", "bn": "bn_IN-rasa_female-medium", "hi": "hi_IN-rasa_female-medium",
         "es": "es_ES-davefx-medium", "fr": "fr_FR-siwis-medium", "de": "de_DE-thorsten-medium", "it": "it_IT-paola-medium",
         "pt": "pt_BR-faber-medium", "nl": "nl_NL-pim-medium", "ru": "ru_RU-irina-medium", "uk": "uk_UA-lada-medium",
         "pl": "pl_PL-gosia-medium", "cs": "cs_CZ-jirka-medium", "sv": "sv_SE-nst-medium", "no": "no_NO-talesyntese-medium",
         "hu": "hu_HU-anna-medium", "ar": "ar_JO-kareem-medium", "zh": "zh_CN-huayan-medium", "ja": "ja_JP-kokoro-medium",
         "ur": "ur_PK-fasih-medium", "fa": "fa_IR-amir-medium", "te": "te_IN-padmavathi-medium", "ml": "ml_IN-meera-medium",
         "ne": "ne_NP-chitwan-medium", "el": "el_GR-rapunzelina-medium"}
