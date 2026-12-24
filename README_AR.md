# Cinematic Skill — النسخة العربية المطوّرة (v2.0)

نسخة مطوّرة من مستودع `Moh4696/cinematic-skill` (ترخيص **MIT**) لإنتاج الأفلام الوثائقية والسردية بالكود محلياً بدون الحاجة لكرت شاشة قوي، مع دعم كامل للغة العربية واتجاه `RTL` وبيئة **Windows**.

## أبرز التحديثات في هذا الإصدار

1. **دعم العربية واتجاه `RTL` في المحرك (`engine.py`):**
   - الكشف التلقائي عن النصوص العربية وتشكيل الحروف المتصلة عبر `arabic-reshaper` و`python-bidi`.
   - رسم النصوص العربية كسلسلة متصلة بدلاً من الرسم حرفاً بحرف.
   - دعم تأثير الظهور التدريجي (`reveal`) من اليمين إلى اليسار دون كسر اتصال الحروف.
   - إضافة أدوار خطوط عربية مخصصة (`ar_cond`, `ar_body`, `ar_serif`).
2. **إصلاح الترجمة العربية (`captions.py`):**
   - إصلاح حساب مدة الكلمة في `words_with_times` ليشمل الحروف العربية (`\u0600-\u06FF`).
   - دعم علامات الترقيم العربية (`،؛؟`) عند تقسيم السطور.
   - اتجاه `RTL` كامل في نمط `highlighter` وحل مشكلة ظل النص العربي في نمط `clean`.
3. **خطوط عربية مفتوحة الترخيص (`get_fonts.py`):**
   - إضافة خيار `--arabic` لتنزيل خطوط `Cairo` و`Tajawal` و`Amiri` (رخصة `SIL Open Font License 1.1`) مع توثيق التراخيص في `fonts/LICENSES.txt`.
4. **دعم الصوت على Windows والعربية (`tts_say.py`):**
   - دعم `edge-tts` عبر `--edge-voice ar-SA-HamedNeural` (تحقق من شروط الاستخدام التجاري قبل النشر).
   - دعم محرك Windows SAPI المدمج تلقائياً عبر PowerShell.
   - الإبقاء على خيار `--cmd` لربط `Piper TTS` المحلي الأوفلاين.
5. **توافق UTF-8 الكامل على Windows:**
   - فرض `encoding="utf-8"` عند قراءة ملفات المشاريع عبر 11 سكربتاً لمنع أخطاء `cp1252`.

## التثبيت السريع على Windows

1. شغّل `setup_windows.bat` (يتأكد من وجود `ffmpeg` على `PATH`).
2. لتنزيل الخطوط العربية لمشروعك:
   ```bash
   python skills/cinematic-film/scripts/get_fonts.py --project my-film --arabic
   ```
3. لتوليد تعليق صوتي عربي (اختياري):
   ```bash
   pip install edge-tts
   python skills/cinematic-film/scripts/tts_say.py --project my-film --edge-voice ar-SA-HamedNeural
   ```
