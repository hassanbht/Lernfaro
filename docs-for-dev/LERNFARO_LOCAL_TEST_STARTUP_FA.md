# راه‌اندازی محیط آزمون محلی Lernfaro (فارسی)

این سند فقط کاری را می‌گوید که در فاز C16 واقعاً اجرا و آزموده شده است.

## ۱. پیش‌نیازها

| نیاز | جزئیات |
| --- | --- |
| ویندوز با PowerShell | دستورها با Windows PowerShell 5.1 آزموده شده‌اند |
| پایتون پروژه | `D:\Project\DeepTutor-Product\.venv\Scripts\python.exe` (از قبل ساخته شده) |
| Node و بسته‌های وب | `D:\Project\DeepTutor-Product\web\node_modules` (از قبل نصب شده) |
| ساخت فرانت‌اند | یک‌بار `npm run build` در پوشهٔ `web`؛ اسکریپت وجود `.next` را بررسی می‌کند |
| درگاه واقعی | لازم نیست. محیط دستی از تولیدکنندهٔ ساختگی استفاده می‌کند |

## ۲. پوشهٔ پروژه

```
D:\Project\DeepTutor-Product
```

هیچ نسخهٔ دیگری از پروژه برای آزمون ساخته نمی‌شود؛ فقط «خانهٔ اجرا» جداست.

## ۳. خانهٔ آزمون و محل داده‌ها

```
D:\AI\release-validation\c16\manual\
├─ data\            ← پایگاه‌داده‌ها، کاربران، کتابخانه، دوره‌ها
├─ logs\            ← backend.out.log ، backend.err.log ، frontend.*.log
├─ run\             ← فایل‌های pid
└─ credentials.txt  ← نام کاربری و رمز حساب‌های ساختگی (فقط محلی)
```

دادهٔ کاربر واقعی در `D:\Project\DeepTutor-Product\data` است و **هیچ‌گاه** در این
محیط استفاده نمی‌شود.

## ۴. دستورهای اصلی

```powershell
cd D:\Project\DeepTutor-Product

# اجرا (بک‌اند + فرانت‌اند، تا آماده‌شدن هر دو صبر می‌کند)
.\scripts\manual_acceptance.ps1 -Action start

# ساخت حساب‌های ساختگی (فقط بار اول؛ بارهای بعد بی‌اثر است)
.\scripts\manual_acceptance.ps1 -Action seed

# وضعیت سرویس‌ها و مسیر لاگ‌ها
.\scripts\manual_acceptance.ps1 -Action status

# بازکردن مرورگر
.\scripts\manual_acceptance.ps1 -Action open

# توقف فقط همین دو سرویس
.\scripts\manual_acceptance.ps1 -Action stop

# اجرای دوباره بدون پاک‌شدن داده
.\scripts\manual_acceptance.ps1 -Action restart
```

آدرس برنامه: **http://127.0.0.1:3410**
آدرس بک‌اند (فقط برای بررسی سلامت): **http://127.0.0.1:8410/health**

## ۵. حساب‌ها

رمزها در `D:\AI\release-validation\c16\manual\credentials.txt` هستند.
برای دیدن:

```powershell
Get-Content D:\AI\release-validation\c16\manual\credentials.txt
```

| حساب | نقش | کاربرد |
| --- | --- | --- |
| `manual-admin` | مدیر | اولین کاربر خانه؛ تنظیمات، مدیریت کاربران، کارخانهٔ دوره |
| `manual-learner` | زبان‌آموز | آزمون دسترسی، تمرین، مسیر یادگیری |

اگر رمز را گم کردید: فایل `credentials.txt` را پاک کنید و روی یک خانهٔ تازه
`-Action seed` بزنید، یا حساب را از رابط کاربری بازنشانی کنید. رمزها هرگز در Git
نوشته نمی‌شوند.

## ۶. درگاه و مدل

در محیط دستی این متغیرها تنظیم می‌شوند:

```
DEEPTUTOR_COURSE_FACTORY_PROVIDER=deterministic-test-fake
DEEPTUTOR_QUESTION_DRAFTING_PROVIDER=deterministic-test-fake
```

یعنی تولید طرح، درس و تمرین **بدون تماس با شبکه و بدون هزینه** انجام می‌شود.
اگر می‌خواهید درگاه واقعی را بیازمایید، تنظیمات درگاه را در رابط کاربری وارد کنید؛
برای آزمون خودکارِ درگاه، اسکریپت
`D:\AI\release-validation\c16\gateway\journey.py` و پشتهٔ
`lernfaro-gettok-c16` وجود دارند (بیرون از مخزن، محلی).

**هرگز** کلید ارائه‌دهندهٔ پولی را در این محیط وارد نکنید.

## ۷. ماندگاری بین نشست‌ها

`stop` فقط فرایندها را می‌بندد. داده در `manual\data` می‌ماند و `start` بعدی همان
سازمان، کاربران و دوره‌ها را برمی‌گرداند. برای شروع تازه:

```powershell
.\scripts\manual_acceptance.ps1 -Action reset -ConfirmReset
```

`reset` پوشهٔ قبلی را **حذف نمی‌کند**؛ آن را به
`manual-reset-<تاریخ-ساعت>` تغییر نام می‌دهد.

## ۸. دیدن لاگ‌ها

```powershell
Get-Content D:\AI\release-validation\c16\manual\logs\backend.err.log -Tail 40
Get-Content D:\AI\release-validation\c16\manual\logs\frontend.err.log -Tail 40
```

خطای شناخته‌شده و بی‌خطر:

```
⚠ "next start" does not work with "output: standalone" configuration.
```

این یک هشدار است؛ سرور به‌درستی سرویس می‌دهد (ریشه به `/login` هدایت می‌شود و هر
۲۱ آزمون مرورگری قبول شده‌اند). برای استقرار کانتینری، مسیر رسمی
`node .next/standalone/server.js` است.

## ۹. پشتیبان‌گیری و بازگردانی (آزمون بندهای ۲۷ و ۲۸)

```powershell
.\.venv\Scripts\python.exe scripts\backup_restore.py backup `
  --source D:\AI\release-validation\c16\manual\data `
  --dest   D:\AI\release-validation\c16\backup

.\.venv\Scripts\python.exe scripts\backup_restore.py verify `
  --backup D:\AI\release-validation\c16\backup

.\.venv\Scripts\python.exe scripts\backup_restore.py restore `
  --backup D:\AI\release-validation\c16\backup `
  --dest   D:\AI\release-validation\c16\restore\data
```

بازگردانی را روی مقصدی جدا انجام دهید؛ خانهٔ آزمون فعلی را بازنویسی نکنید.

## ۱۰. اگر سرویسی بالا نیامد

| نشانه | بررسی |
| --- | --- |
| `backend FAILED` | `logs\backend.err.log`؛ پورت ۸۴۱۰ آزاد است؟ |
| `frontend FAILED` | `web\.next` وجود دارد؟ `logs\frontend.err.log` چه می‌گوید؟ |
| «Auth is disabled» | متغیر `AUTH_ENABLED=true` باید هنگام شروع بک‌اند تنظیم شود؛ اسکریپت خودش این کار را می‌کند |
| پورت اشغال است | `netstat -ano | findstr :3410` و سپس `-TestHome`/`-BackendPort`/`-FrontendPort` را تغییر دهید |

## ۱۱. پایان کار

```powershell
.\scripts\manual_acceptance.ps1 -Action stop
```

اگر پشتهٔ درگاه آزمایشی را هم بالا آورده‌اید:

```powershell
docker compose -f D:\AI\gateway-runtime\gettok-stack\compose.yml `
               -f D:\AI\gateway-runtime\gettok-stack\compose.c16.yml down
```

این دستور فقط کانتینرهای همان پروژه (`lernfaro-gettok-c16`) را می‌بندد و به حجم
دادهٔ `lernfaro-gettok-c14_pgdata` دست نمی‌زند.
