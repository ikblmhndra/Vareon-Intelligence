# Changelog

Format ngikutin [Keep a Changelog](https://keepachangelog.com/), versi
ngikutin `pyproject.toml` (root). Baca lewat `GET /api/changelog` (API,
router `changelog.py`) -- parser-nya expect header persis
`## [versi] - tanggal`, jangan ubah formatnya tanpa liat
`apps/api/src/cti_api/routers/changelog.py`.

## [0.8.23] - 2026-12-29

**Perbaikan: worker tidak lagi menghabiskan koneksi Postgres, job LLM menunggu saat model dihentikan provider, dan draft email CVE tahan gangguan model.** Tanpa migrasi dan tanpa setting baru.

### Diperbaiki
- Task berkala di `worker` menutup koneksi database-nya setiap selesai. Sebelumnya koneksi hanya dilupakan dan bisa menumpuk sampai Postgres menolak semua klien (`too many clients already`), seperti di prod 2026-12-29.
- Gateway LLM yang membalas HTTP 410 (model dihentikan) membuat job dijadwalkan ulang, sama seperti gangguan gateway lain. Sebelumnya job tweet terhapus permanen dan job artikel/TTP langsung gagal. Aturan ini sekarang berlaku untuk semua status error HTTP dari gateway.
- Draft email CVE mencoba ulang (maksimal 3 percobaan) saat model berstatus DEGRADED, balasannya kosong, atau JSON-nya rusak. Kalau tetap gagal, API membalas 503 dengan pesan yang jelas, bukan 500 berisi pesan mentah provider.
- Toast "Draft email failed" menampilkan pesan error-nya saja, bukan JSON mentah.

## [0.8.22] - 2026-12-19

**Fitur: personal access token (PAT) supaya user bisa memanggil API dari curl, Postman, atau skrip tanpa login web, dan halaman API docs jadi Swagger UI standar.** Satu migrasi (`c4f1a9e2d7b3`), tanpa kunci `.env` baru. nginx sekarang meneruskan `/api/` ke cti-api; deploy compose otomatis, host-nginx harus menerapkan `nginx-cti.conf.example` manual.

### Ditambahkan
- Token `vrp_...` yang dibuat user sendiri lewat menu avatar, "Personal access tokens" (`/account/tokens`): akses `read` (hanya GET/HEAD) atau `full`, masa berlaku wajib 1-365 hari (default 90), maksimal 20 token aktif per user. Token bertindak sebagai user pembuatnya dengan role, permission, dan client yang berlaku saat itu, jadi perubahan role langsung berlaku. Hanya hash sha256 yang disimpan; token asli muncul sekali saat dibuat.
- Endpoint kelola token sendiri `/api/auth/tokens` (hanya sesi login) dan endpoint admin `/api/admin/personal-tokens` (permission `manage_users`), daftar admin di `/admin/tokens`. Audit `pat_create` dan `pat_revoke`.
- Halaman `/api-docs` berupa Swagger UI standar (`swagger-ui-dist`) di tab baru. Tombol Authorize menerima PAT; bila kosong, request lewat `/api/proxy` memakai sesi.

### Diubah
- nginx meneruskan `/api/` ke cti-api, kecuali `/api/proxy/` dan `/api/auth/(login|logout|me)` yang tetap ke web; `/api/auth/init` mengembalikan 404 di host publik. Akibatnya `/api/auth/me` dengan PAT di host publik memberi 401 (dijawab web); uji PAT dengan mis. `/api/articles`.
- Ganti password sendiri dan reset password oleh admin mencabut semua PAT user tersebut. PAT tidak bisa mengelola PAT, ganti password, atau logout. Token `read` ditolak (403) di endpoint POST walau hanya membaca, mis. `/api/cve/cisa-lookup`.

## [0.8.21] - 2026-11-18

**Fitur: laporan bulanan "Logbook Threat Information Feeds" dibuat langsung dari registry scraper Vareon.** Laporan lama datang dari skrip di host Rundeck yang sudah dimatikan, jadi isinya menggambarkan job lama (194 dari 200 baris "Disabled"). Tanpa migrasi dan tanpa kunci `.env`; restart `beat` supaya jadwal baru terbaca.

### Ditambahkan
- Task `report.feeds_logbook` (beat `report-feeds-logbook`, tiap hari 07:00 waktu lokal) yang hanya bekerja di hari terakhir tiap bulan: membangun workbook Excel di template dokumen perusahaan (satu baris per scraper: Added Date, Domain, Status, Method, Source Link, Last Update, Notes, plus blok tanda tangan) dan mengirimnya ke topik Telegram `logbook`. Sekali per bulan lewat `JobState` `feeds_logbook.last_report_month`; run manual dengan `day` selalu mengirim dan tidak menyentuh state itu; kirim ulang bulan lampau tidak memuat scraper yang ditambahkan sesudah periode itu.
- Kolom Status dan Notes diturunkan dari registry, config, dan `scraper_runs`; keduanya potret saat laporan dibuat. Aturan Notes: scraper yang dimatikan diberi `paused_reason` bila ada, lalu `REPLACED BY CVE MIRROR`, `DISABLED` (dimatikan lewat kode), atau `TEMPORARY DISABLED`; scraper yang jalan diberi `NOT RUNNING` (mati), `NO RUN RECORDED` (belum ada run), `ERROR` (3 run selesai terbaru semuanya gagal dan tidak satu pun `backpressure`), atau `-`.
- `ScraperMeta.added` (tanggal sumber mulai dikoleksi) dan `source_url` (bila family scraper tidak punya URL) kini terisi di seluruh 100 scraper. Keduanya wajib untuk scraper baru: contract test gagal bila `added` kosong atau tidak ada URL sumber yang bisa diturunkan.

## [0.8.20] - 2026-11-17

**Perbaikan: enrichment reputasi IOC (VirusTotal, OTX) tidak lagi macet karena nilai IOC yang rusak.** Cek prod 16 Nov: `ioc.enrich_pending` crash tiap 15 menit dengan `InvalidURL` karena 16 IOC berisi baris baru (mis. `2.34.2.\n16`, `and @peteo.\ninitial`). IOC itu tidak pernah dapat kartu, jadi tetap di kepala antrean, dan 742 domain, 554 URL serta sekitar 670 hash tidak pernah di-enrich. Tanpa migrasi dan tanpa kunci `.env`.

### Diperbaiki
- `ioc.enrich_pending`: nilai yang mengandung spasi atau karakter tak tercetak dilewati sebelum lookup (kartu `unknown`, alasan `malformed value (contains whitespace)`), dan `httpx.InvalidURL` dari lookup menjadi kartu `unknown` alih-alih exception yang menghentikan seluruh run.
- Extractor IOC tidak lagi mencocokkan lintas baris: spasi di sekitar pemisah defang hanya spasi/tab, sehingga IP, email, URL, dan domain defang tidak lagi tersambung dengan kata di baris berikutnya.

**Saat upgrade dari 0.8.19:** `make deploy`, tidak ada langkah lain. 16 IOC rusak yang sudah tersimpan dibiarkan (kini dilewati enrichment); menghapusnya opsional dan butuh izin. Runbook: `docs/prod-upgrade/0.8.20.md` dan `docs/PROD_UPGRADE_0.8.19_TO_0.8.20.md`.
## [0.8.19] - 2026-11-17

**Klasifikasi tweet pindah dari scraper ke antrean enrich yang persist-first, dengan prompt pendek dan gate relevansi lokal, supaya biaya LLM tweet turun.** Di prod, `classify_tweet` dipanggil 1.674 kali dalam 7 hari untuk hanya 978 tweet yang tersimpan, dengan sekitar 4.144 prompt token per panggilan, sekitar 75 % dari seluruh token LLM. Sekarang scraper `tweet_alerts_*` dan `monitor_x` hanya menyimpan tweet sebagai job `tweet` di `enrich_jobs` (satu panggilan LLM per tweet, dengan breaker dan jadwal ulang yang sama dengan job `classify`), prompt khusus tweet jauh lebih pendek, dan gate relevansi lokal menjawab tanpa LLM begitu datanya cukup. Tiga migrasi aditif (`e3b7c5a9d1f4`, `f4c8a2d6b9e1`, `a7d3e1b5c9f2`) dijalankan otomatis oleh `make deploy`. Tanpa kunci `.env` baru.

### Ditambahkan
- Job `tweet` di `enrich_jobs` (migrasi `e3b7c5a9d1f4`): scraper menyimpan tweet sebagai job sebelum panggilan LLM apa pun; worker `enrich.llm` yang mengklasifikasi, menyimpan ke `tweets`, dan mengirim alert Telegram per topik.
- Tabel `tweet_verdicts` (migrasi `f4c8a2d6b9e1`): vonis setiap tweet, termasuk yang ditolak, sebagai bahan latih gate tweet.
- `relevance_models.kind` (migrasi `a7d3e1b5c9f2`): satu model relevansi aktif per jenis (artikel dan tweet).
- Prompt klasifikasi tweet pendek tersendiri (`TWEET_PROMPT_VERSION`) dan `python -m cti_enrich.tweet_prompt_eval` untuk mengukur kesesuaiannya dengan prompt lama.
- Data health: jumlah job tweet dan blok "Tweets relevance" untuk gate tweet.

### Diubah
- `tweet_alerts_1h`, `tweet_alerts_30m`, dan `monitor_x` tidak lagi memanggil LLM di `fetch()`. Alert Telegram untuk tweet kini keluar dari worker enrich, sekitar 2 menit sesudah scrape (sebelumnya langsung di scraper).
- Tweet yang dijawab gate tanpa LLM tidak punya negara; korban Tier 1 tetap dipakai bila insidennya terkonfirmasi.
- `tools/ops/requeue_enrich_jobs.py` juga menghapus job `tweet` saat persiapan rollback.

### Saat upgrade dari 0.8.18:
- `make deploy` menjalankan tiga migrasi di atas. Gate tweet baru aktif sesudah `tweet_verdicts` mencapai minimum latih (1.000 contoh, minimal 100 per kelas) dan model tweet dilatih; sebelum itu semua tweet lewat LLM dengan prompt pendek.
- Cek sesudah deploy dan rollback: `docs/prod-upgrade/0.8.19.md` dan `docs/PROD_UPGRADE_0.8.18_TO_0.8.19.md`.
## [0.8.18] - 2026-11-17

**Tabel ticket di CVE Tracker → Ticketing kini berhalaman, dan urutan daftar CVE bisa dipilih.** Prod menampilkan 1.300 ticket Open dalam satu tabel. Tabel memakai pager bernomor yang sama dengan daftar CVE dan Scrapers: 25 baris per halaman (25/50/100 lewat "Rows per page", diingat per browser). Hitungan status, pencarian, dan sakelar "Include false positives" tetap melihat seluruh ticket. Daftar CVE punya pilihan "Sort by" (detected, published, risk); default kini detected (CVE yang paling baru ditemukan di atas), sebelumnya selalu risk. Tanpa migrasi, tanpa kunci `.env`.

### Diubah
- Ticketing: pager di bawah tabel ("Showing 1-25 of N"); ganti status, pencarian, sakelar FP, atau ukuran halaman kembali ke halaman 1. Panel kanan menampilkan ticket yang dipilih, atau ticket pertama di halaman yang sedang tampil.
- CVEs: pilihan "Sort by" di kartu daftar (detected/published/risk, terbaru atau tertinggi dulu), default detected; subjudul mengikuti ("445 CVEs - sorted by detected date"). Ganti urutan kembali ke halaman 1. `GET /api/cve` menerima `sort_by=detected` (urut `detected_on`); default API tetap `published`.

**Saat upgrade dari 0.8.16:** `make deploy`, tidak ada langkah lain. Runbook: `docs/prod-upgrade/0.8.18.md` dan `docs/PROD_UPGRADE_0.8.16_TO_0.8.18.md`.

## [0.8.16] - 2026-11-08

**Redesain FigCraft: tiga sumber data baru untuk halaman PIR, Intelligence, dan MITRE, penyeragaman tema web, dan redesain CVE Tracker beserta tambahan backend-nya.** API mendapat cakupan PIR per minggu, seri harian per entitas yang melonjak, dan layer ATT&CK Navigator yang sama persis dengan heatmap yang terlihat. Web memakai satu skala tier risiko, border field yang terbaca, dan fokus yang jelas. Halaman Exec dirombak: brief eksekutif harian tersimpan dan papan Analyst. Tiga migrasi aditif (`b7d41e9a2c63`, `c4e8a1f2b9d6`, `d9f2b6a4c1e7`) dijalankan otomatis oleh `make deploy`, dan satu dependency baru (`email-validator`). Tanpa kunci `.env`. Halaman X Intel, Recap, dan Newsletter ikut didesain ulang (tanpa migrasi), begitu juga halaman operasi Scrapers dan Data health (tiga field aditif di `GET /api/data-health`, tanpa migrasi). Halaman Login, sesi, dan Admin juga didesain ulang (halaman Access, tanpa migrasi). Dashboard juga didesain ulang (satu migrasi aditif `d9f2b6a4c1e7`).

### Ditambahkan
- `GET /api/pir/{pir_id}/coverage/weekly`: jumlah artikel per minggu untuk grafik cakupan PIR.
- `GET /api/spikes`: respons kini bertipe (`SpikesResponse`) dan punya blok `daily`, yaitu seri harian per entitas yang melonjak. Key lama tidak berubah.
- `GET /api/mitre/navigator-layer` dan `/navigator-export`: parameter opsional `top_rows`, `top_ttps`, `ttp_source` supaya layer yang diekspor sama dengan heatmap yang sedang tampil.
- CVE Tracker, risk score 0-100 per CVE dan urutan berdasarkan risk (`sort_by=risk`).
- CVE Tracker, putusan KEV (`kev_date_added`, `kev_due_date`, `kev_required_action`) di respons CVE, tampil di panel detail.
- Ticketing: sakelar "Include false positives" (`include_fp`), default mati.
- CVE Tracker, filter tab False positive dengan alasan FP (`fp_reason`) dan catatan (`fp_note`), disimpan di `cve_false_positives`.
- Ticket: timestamp `updated_at`/`updated_by` dan `escalation_notified_at`, plus export XLSX ticket.
- Tim pemilik (`cve_owner_teams`): CRUD tim dengan email lead. Eskalasi ticket membuat DRAFT email ke lead tim lewat Microsoft Graph (tanpa Telegram, tidak terkirim otomatis, tidak diulang saat ticket disimpan ulang).
- Techstack: jumlah match per entri dan coverage; sembunyikan produk katalog per klien (`catalog_family_hides`).
- CVE DB: info sinkron mirror dan penanda `covered_by_vendor`.
- Status cek CVE: `running_since` dan coba ulang per sumber.
- Lookup CVE langsung (NVD, CIRCL, Exploit-DB, EPSS), di-cache dan dibatasi rate-nya.
- Dry run lockfile, kolom ecosystem dan path sumber (`monitored_packages.source_path`), parser `Gemfile.lock`, `yarn.lock`, dan `go.sum`.
- Web: CVEs master/detail dengan urutan risk, tab Open/Acknowledged/False positive, menu More actions dan mode Select; Ticketing master/detail dan Teams.
- Web: halaman Intelligence (PIR, RFI, Source reliability, IOC, Entities, MITRE, Risk matrix, Early warning, Campaign clusters) mengikuti mockup FigCraft: header per tab, preset rentang waktu + Custom, dan panel detail.
- PIR: preview jumlah artikel di form, daftar RFI terkait dan kampanye yang cocok. `GET /api/pir?include_campaigns=true` menjalankan pipeline kampanye tanpa cache; halaman PIR mengambilnya di latar belakang. Link PIR ke kampanye membawa `&days=30` dan halaman Campaign clusters membaca `?days=`.
- RFI: hitungan per status dan pencarian.
- Source reliability: filter origin dan export CSV (`GET /api/sr/entries/export`).
- IOC: export CSV (`GET /api/iocs/export`) dan catatan pada allowlist. Kedua export butuh izin `export_data`, menulis audit log, dan melindungi sel dari formula CSV. Export IOC dibatasi 50.000 baris dan memberi header `X-Export-Truncated` bila terpotong; export Source reliability dibatasi 5.000 baris tanpa header itu (satu baris per sumber).
- Entities: ringkasan AI di profil entitas dan jumlah artikel; daftar diurutkan menurut sebutan 30 hari terakhir (`sort=mentions`), seri dipecah nama lalu id; `total` hanya dikirim di halaman pertama.
- Newsroom: parameter URL `actor`, `industry`, `ttp`, `from`.
- Exec, brief eksekutif harian tersimpan: satu untuk seluruh platform dan sama untuk semua klien (tabel `exec_briefs`, per tanggal Jakarta). Dibuat otomatis oleh task `exec.brief_daily` mulai 06:00 WIB dengan filter default 90 hari, dicoba lagi tiap jam sampai 18:00 WIB kalau belum ada (paling banyak satu panggilan LLM sukses per hari), dan disimpan 30 hari (`exec.purge_briefs`, 03:45 UTC). `beat` harus di-restart supaya jadwalnya terbaca.
- `GET /api/exec/brief` dan `GET /api/exec/brief/dates`: baca brief tersimpan dan tanggal yang tersedia.
- `GET /api/exec/dashboard-v2`: `monthly_totals`, velocity dan dua sektor teratas per aktor di leaderboard, serta aktor teratas per sektor.
- Web: halaman Exec dipecah jadi Briefing dan Analyst board (`?view=`), dengan baris More signals (campaign clusters, source reliability, tren negara); dialog IOC "Remove from feeds" menampilkan error di dalam dialog.
- X Intel: pencarian kini juga mencocokkan handle, nama korban, dan CVE (`%` dan `_` dicocokkan apa adanya). `GET /api/tweets` dan `/api/tweets/stats` punya filter opsional `has_cve` dan `signal` (`ot`, `zero_day`, `databreach`, `report`).
- X Intel: `GET /api/tweets/stats` menambah statistik periode (insiden terkonfirmasi, APAC, CVE, data breach, zero-day, OT) dan `top_victims` (korban paling sering disebut).
- Web: halaman X Intel, Recap, dan Newsletter didesain ulang mengikuti mockup FigCraft (komposer tiga kolom; Export PDF recap lewat cetak browser).
- Data health: alur pipeline 24 jam / 7 hari (item diambil, item baru, artikel terbit, field `pipeline`), kedalaman tujuh antrean Celery (`queues.depths`, null kalau Redis tidak terbaca), dan grafik panggilan LLM per jam untuk 24 jam terakhir (`llm.calls_per_hour`, 24 bucket UTC `{hour, ok, failed}`).
- Web: halaman Scrapers dan Data health didesain ulang mengikuti mockup FigCraft; panel samping (riwayat run, ringkasan config, aksi, hasil dry run) menggantikan dialog detail scraper, ditambah tile status dan bagian "More checks" di Data health.
- Web: halaman Admin dipecah menjadi tujuh rute dengan navigasi samping (Users, Roles, Password policy, Clients, API tokens, Audit log, Third-party keys), ringkasan di halaman Users, dan ekspor CSV audit log.
- Web: dialog "Your session has ended" menggantikan pengalihan diam-diam ke `/login` saat sesi berakhir.
- Login 429 mengirim `Retry-After` (1-60 detik) dan tombol login menghitung mundur.
- `GET /api/auth/me` mengirim `signed_in_at`.
- Dashboard baru: hero "Needs action" dengan peta sinyal APAC, lead story dengan alasan peringkat, "By the numbers", Must read, Trending aktor / malware / CVE, empat grafik 30 hari, CVE watchlist, dan bagian "More".
- Kolom `articles.summary` (kutipan ringkasan ekstraktif, maksimal 600 karakter) dan field `summary` serta `first_seen_at` di respons artikel.
- `limit` di `GET /api/dashboard/cve-exposure`; `kinds` dan `ransomware_group` di `GET /api/dashboard/trending`; lima field baru di `GET /api/dashboard/attention`.

### Diubah
- Deteksi spike (Early Warning dan industry spikes di dashboard eksekutif): mean dan simpangan baku baseline kini menghitung hari tanpa artikel sebagai 0, sama dengan seri `daily`. Dulu hanya hari yang ada artikelnya yang dihitung, sehingga garis baseline lebih tinggi daripada batang hariannya dan entitas yang jarang muncul mendapat z-score terlalu kecil. Akibatnya jumlah dan urutan anomali berubah sesudah deploy, ke dua arah: entitas jarang bisa muncul, entitas yang hitungan hariannya naik-turun bisa hilang. Entitas tetap butuh minimal 5 hari baseline yang ada artikelnya.
- MITRE: tombol "Open in Navigator" kini membuka ATT&CK Navigator dan mengunduh layer, dengan petunjuk "Open Existing Layer → Upload from local". Link `#layerURL=` lama tidak pernah bisa dipakai di balik login.
- Web: satu skala tier risiko di risk matrix (LOW 0-39, MED 40-69, HIGH 70-100).
- Web: ring fokus berwarna ink, warna warning `#A04A07`, aturan breakpoint di `lg` (1024px), dan token border `--input` yang lebih gelap (kontras minimal 3:1) untuk Input, Textarea, Select, dan Checkbox.
- Web: shell baru mengikuti mockup FigCraft. Navigasi atas (masthead) dengan menu "More" menggantikan sidebar; di bawah 1024px menjadi tombol Menu. Utility bar memuat pemilih klien dan menu akun.
- Web: tombol (semua state), field, tab bergaris bawah dan pil, kontrol segmented, chip, kartu, tabel, dialog, dan panel state kosong/error mengikuti mockup. Kartu kini datar berbingkai (tanpa bayangan), judul dialog semibold, dan badge memakai ring fokus ink.
- Web: CVE Tracker (CVEs, Ticketing, Monitored Tech, All Tech, CVE DB, Dashboard, Packages) tampil master/detail mengikuti mockup FigCraft; panel samping menggantikan modal detail; chip status Open jadi merah; semua waktu memakai zona waktu browser.
- Web: tab Ticketing disembunyikan untuk role tanpa `manage_cve`.
- Lockfile: dengan ecosystem "Detect from file", nama file yang tidak dikenali kini membalas 422 (dulu diam-diam diparse sebagai `requirements.txt`); ecosystem eksplisit tetap memaksa parsernya. `source_path` dipotong 500 karakter.
- Ticket: `owner_email` baru atau yang diubah harus email sah dan paling panjang 200 karakter (spasi pinggir dibuang); nilai lama yang tidak diubah tetap bisa disimpan ulang. Status ticket dengan alias lama (Pending, Completed, Not Affected, Not Applicable) dinormalkan di Ticketing.
- Lookup CVE langsung: hasil "tidak ditemukan di mana-mana" di-cache 10 menit, bukan 6 jam.
- Web: dialog detail IOC dan drill TTP jadi panel samping; tab RFI default Open; grid MITRE default 10 x 12.
- Web: kartu sinkron ATT&CK pindah dari Entities > Techniques ke halaman MITRE heatmap.
- `POST /api/exec/brief`: `days` dibatasi 7-365, tidak lagi menghitung bagian khusus analis atau per klien, menyimpan hasilnya sebagai brief bersama hari ini (menggantikan brief scheduler untuk semua klien) dan mengembalikan `ExecBriefOut` (dulu `{brief, generated_at}`). Gagal LLM membalas 502. Tetap butuh `manage_intel`.
- Web: tombol Export CSV di Exec hanya tampil untuk role dengan `export_data`.
- Web: tombol Apply/Reset di X Intel diganti filter langsung; riwayat newsletter dibuka sebagai panel samping.
- Web: waktu di halaman Scrapers dan Data health memakai zona waktu browser; label nada Data health menjadi OK / WATCH / ACTION; tombol tulis scraper disembunyikan tanpa izin `manage_scraper`.
- Web: Recap mengganti bar Week/Day + tanggal + Load dan sidebar riwayat dengan state URL, Select History dan tombol Previous; Generate dan Force Regen digabung jadi satu dialog.
- Reset password oleh admin kini mewajibkan pengguna itu memilih password baru saat login berikutnya (`force_pw_change`); sampai itu selesai, endpoint lain membalas 403 "Password change required". Pengguna yang sudah ada tidak terpengaruh.
- Web: halaman login berbahasa Inggris dan tidak lagi menampilkan pesan mentah dari API; ganti password wajib dilakukan langsung di halaman login, lalu masuk ulang otomatis.
- Dashboard: periode bawaan menjadi 7 hari dengan pilihan 24 jam; teks Dashboard berbahasa Inggris; kalimat brief dan "Updated HH:MM" tidak lagi ditampilkan; grup ransomware teratas menjadi lima.
- Newsroom: halaman depan didesain ulang (teks Inggris, periode ada di URL, rubrik mempersempit daftar, enam kartu topik, empat state). Tab Filtered kini tampil untuk setiap pengguna dengan izin `view_news`, tombolnya diatur per izin. Pencarian artikel kini juga mencocokkan nama aktor dan CVE id (`%` dan `_` dicocokkan apa adanya). Tanpa migrasi, tanpa key `.env` baru, tanpa perubahan kontrak.
- Newsroom, All articles didesain ulang: daftar master-detail dengan panel baca, filter grade reliabilitas sumber (`reliability_grade` di `GET /api/articles`, artikel tanpa grade tidak ikut saat filter aktif), dan blok IOC di pembaca lewat `GET /api/articles/{article_id}/iocs` (`ArticleIocsOut`: `items` berisi `type`, `value`, `context`, `reputation`, plus `total`; maksimal 200 item). Link dari Newsroom dan Intelligence kini membuka All articles; sheet daftar lama dihapus. Tanpa migrasi, tanpa key `.env` baru.
- Web, perbaikan hasil audit UI (hanya web, tanpa migrasi, tanpa key `.env`, tanpa perubahan kontrak):
  - Layout memakai lebar layar penuh sampai 1920 px (gutter 40 px mulai 1024 px), tidak lagi kolom 1328 px. Komponen ikut ukuran kartunya: heatmap (Risk matrix, MITRE, Sector heatmap) melebar dengan kolom sama rata, peta Needs action proporsional, kartu Lead story/Top story/Threat actors dan grafik dalam satu baris ikut tinggi barisnya.
  - Satu gaya grafik di semua halaman: garis lurus, titik hanya saat hover, legenda berbentuk garis/titik, tanggal sumbu pendek ("8 Nov") tanpa diputar.
  - Warna punya arti: tile KPI diberi aksen menurut jenisnya (ancaman merah, kerentanan amber, intel teal lewat token baru `--intel`, operasi biru); kategori (sektor, jenis berita, negara) berwarna tetap menurut nama di semua halaman, termasuk share bar. Palet `--chart-*` diseimbangkan ulang dan dicek skrip `pnpm check:palette` (jarak warna dan kontras, terang dan gelap).
  - Font: IBM Plex Mono hanya untuk string mesin (hash, nilai IOC, IP, URL, query, cron); ID CVE/ATT&CK dan angka memakai Google Sans Flex dengan angka tabular.
  - Kartu Lead story, Top story, dan Threat actors tidak lagi melar setengah kosong; radius disamakan.
  - Newsroom All articles membuka artikel pertama otomatis di layar ≥1024 px; sparkline topik tanpa sumbu.
  - CVE: toolbar dirapikan, filter tanggal memakai pemilih tanggal bawaan app (dengan batas From ≤ To dan nilai terbaca pembaca layar), panel ticket muat di 1024 px.
  - Exec: tombol aksi rata kanan di baris filter, "updated just now" tidak terpotong. Entities: kolom ATT&CK ID menampilkan "—" untuk sektor, kolom 30D/90D dipisah, alias tidak dipotong.
  - IOC dan Source reliability: label enum dibuat terbaca ("URL with path", "Vendor research"); tile IOC mengisi baris penuh. Sel kosong heatmap Risk matrix dan Sector heatmap tampil polos.
  - Helper murni baru (warna kategori, label enum, label tanggal) punya unit test `pnpm test:unit` (`node --test`).
  - Dashboard: Lead story yang ringkasannya kosong/pendek menampilkan "Next in line" (artikel prioritas ke-6..8, tidak dobel dengan Must read; query must-read kini 8 artikel, tetap satu request). Needs action: Top countries pindah ke bawah tiga sinyal (bisa diklik ke Newsroom) dan peta setinggi 340 px tanpa panel bertumpuk.
  - Risk matrix: header kolom memakai kode negara ISO (nama lengkap di tooltip dan pembaca layar), semua kolom sama lebar, kartu matriks 2/3 baris; sel kosong heatmap tampil sebagai petak permukaan supaya grid terbaca.
  - CVE Tracker dan Scrapers: "Load more" diganti halaman bernomor dengan pilihan "Rows per page" (CVE 10/25/50/100, Scrapers 25/50/100, default 25), pilihan diingat per daftar di browser.

### Diperbaiki
- `PUT /api/rfi/{id}` dan `PUT /api/pir/{id}`: `null` eksplisit kini mengosongkan field yang boleh kosong (RFI `due_date` dan `linked_pir`; PIR `start_date` dan `end_date`). Dulu nilai yang dikosongkan diam-diam diabaikan. `null` pada field wajib tetap diabaikan.

**Catatan 0.8.16 (Intelligence):** tanpa migrasi untuk bagian ini (head sebelum Exec `b7d41e9a2c63`) dan tanpa key `.env` baru. Ringkasan profil entitas baru terisi sesudah profil dibuat ulang. Export IOC dan Source reliability butuh `export_data`.

**Catatan 0.8.16 (Exec):** migrasi `c4e8a1f2b9d6` membuat tabel `exec_briefs`; tanpa key `.env` baru (jadwal memakai `WORKER__REPORT_UTC_OFFSET_HOURS`). Biaya LLM sekitar satu panggilan per hari; cek lewat `llm_calls` dengan `task = 'exec_brief'`. Brief hari ini muncul sesudah 06:00 WIB.

**Catatan 0.8.16 (Operations):** tanpa migrasi dan tanpa key `.env` baru. Tiga field aditif di `GET /api/data-health` (`pipeline`, `queues.depths`, `llm.calls_per_hour`); rollback cukup image.

**Catatan 0.8.16 (Access):** tanpa migrasi, tanpa key `.env` baru; pengguna yang sudah ada tidak terpengaruh.

**Catatan 0.8.16 (Dashboard):** migrasi `d9f2b6a4c1e7` menambah kolom nullable `articles.summary`, tanpa backfill, tanpa key `.env` baru; artikel lama tidak punya ringkasan.

**Catatan 0.8.16 (Audit log):** halaman Audit log memakai ukuran halaman tetap 50 baris, dan cap waktu di ekspor CSV memakai UTC.

**Saat upgrade dari 0.8.15:** catat jumlah anomali Early Warning per kelompok sebelum deploy untuk dibandingkan (opsional, baca-saja: hitung ticket dengan `owner_email` bukan email dan ticket dengan alias status lama, query di runbook), lalu `make deploy` (migrasi jalan otomatis). Dari prod 0.8.11 (versi yang sedang jalan): ikuti runbook gabungan `docs/PROD_UPGRADE_0.8.11_TO_0.8.16.md`; cek per rilis ada di `docs/prod-upgrade/0.8.16.md`.

## [0.8.15] - 2026-11-08

**Penyesuaian: run `github_poc_monitor` dipercepat dari rata-rata ~18 menit ke target di bawah 15 menit.** Sesudah 0.8.13/0.8.14 di prod, 14 run berturut-turut sukses dan tidak menumpuk, tapi rata-ratanya 1.076 detik, karena di luar 300 pencarian targeted ada pencarian broad dan lookup MITRE. Tanpa migrasi dan tanpa kunci `.env`.

### Diubah
- `github_poc_monitor`: batas pencarian targeted per run turun dari 300 ke 250 (`POC_SEARCH_CAP`). Prod sekarang: 1.425 kandidat (CVE 90 hari terakhir atau KEV) dibagi 6 irisan, jadi tiap CVE dicek tiap ±6 jam (sebelumnya ±5 jam).

**Saat upgrade dari 0.8.14:** `make deploy`, tidak ada langkah lain. Runbook: `docs/prod-upgrade/0.8.15.md` dan `docs/PROD_UPGRADE_0.8.14_TO_0.8.15.md`.

## [0.8.14] - 2026-11-07

**Perbaikan: sweep enrichment CVE (KEV, Exploit-DB, EPSS) tidak lagi menahan lock `cve_tracker` lebih dari satu jam, dan tidak ada dua sweep yang jalan bersamaan.** Pada 6 Nov di prod, satu sweep membuka satu transaksi lebih dari 75 menit selama scraping Exploit-DB. Sweep kedua (sisa antrean sesudah deploy) dan backfill promosi mirror ikut menunggu, sehingga sync dan reconcile CVE berhenti sekitar 35 menit. Tanpa migrasi dan tanpa kunci `.env`.

### Diperbaiki
- `cve.enrichment_sweep`: tiap langkah (KEV, Exploit-DB, EPSS) memakai session sendiri dan langsung di-commit, jadi hasil KEV tersimpan walau langkah sesudahnya gagal.
- Lookup Exploit-DB massal (sweep dan tombol "Exploit-DB Lookup"): commit sesudah daftar CVE dibaca dan sesudah tiap CVE; lookup HTTP berjalan di luar transaksi; tulisan tiap CVE dibungkus savepoint sehingga satu CVE gagal tidak membatalkan yang lain.
- Hanya satu sweep sekaligus: kunci Redis `cti:cve:enrichment_sweep:lock` (TTL 3 jam); sweep kedua langsung selesai dengan status `skipped`.

**Saat upgrade dari 0.8.13:** `make deploy`, tidak ada langkah lain. Runbook: `docs/prod-upgrade/0.8.14.md` dan `docs/PROD_UPGRADE_0.8.13_TO_0.8.14.md`.

## [0.8.13] - 2026-11-06

**CVE Tracker kini punya satu sumber yang menyembuhkan diri sendiri: mirror CVE List V5 dicocokkan tiap jam dengan `deltaLog.json`, CVE yang hilang atau usang diunduh ulang otomatis, dan tugas CVE punya antrean serta worker sendiri sehingga scraper lambat tidak lagi menghambatnya.** Latar belakang: pada 2026-11-06 di prod, pool `worker` penuh oleh 4 run `github_poc_monitor` bersamaan, sync mirror tertinggal lebih dari satu jam, 50 CVE PUBLISHED 2026 tidak ada di mirror, dan 786 CVE lama (terbit 2025) menjadi baris tracker baru karena kernel.org menyentuh recordnya.

**Tanpa migrasi dan tanpa kunci `.env` baru**, tetapi ada satu service compose baru: `worker-cve` (`-Q cve -c 1`, image dan env sama dengan `worker`), dibuat oleh `make deploy` lewat `up -d` dan ikut daftar wait-healthy dan rollback. `beat` harus restart (otomatis di `make deploy`) agar routing antrean baru terpakai.

**Saat upgrade dari 0.8.11 (lewat 0.8.12):** `make deploy`. Reconcile pertama (menit :17) memperbaiki sekitar 50 CVE yang hilang di prod; backlog CVE lama dari `deltaLog` diproses 500 per jam, terbaru dulu. Aktifkan lagi `github_poc_monitor` bila sempat dimatikan manual. Pantau 7 hari (`fixed` reconcile mendekati 0 sesudah hari pertama dan blok CVE ingest tidak `red`, tidak ada celah sync di atas 15 menit, run PoC di bawah 15 menit, tidak ada badai `overlap`), baru set `CVE_MIRROR__KEEP_LEGACY_NEW_CVE=false` dan `up -d worker beat api` (bukan `restart`) untuk mematikan `new_cve`. Rollback: kembalikan flag itu ke `true`. Baris tracker lama dari Path A yang false positive atau REJECTED tidak dibersihkan oleh rilis ini. Runbook: `docs/prod-upgrade/0.8.13.md` dan `docs/PROD_UPGRADE_0.8.11_TO_0.8.13.md`.

### Ditambah
- Tugas `cve.mirror_reconcile` (antrean `cve`, tiap jam menit 17): mengunduh `deltaLog.json` (30 hari, sekitar 24 MB), mengambil `dateUpdated` terbaru per CVE, lalu merencanakan unduh ulang untuk tiap CVE yang tidak ada di `cve_records` atau yang `modified_at`-nya lebih tua dari log (`reconcile_plan` di `cti_core.cve_mirror_sync`, fungsi murni). Memakai pipeline per record dan advisory lock yang sama dengan `cve.mirror_sync`, paling banyak 500 per run, `dateUpdated` terbaru dulu; sisanya dan kegagalan direncanakan ulang run berikutnya tanpa menyentuh `SyncState.pending`. Record yang diunduh tapi sengaja tidak disimpan (bukan PUBLISHED, di luar retensi, tanpa tanggal terbit) dicatat di `skips` pada `job_state["cve_mirror.reconcile"]` dan tidak diunduh ulang selama `dateUpdated`-nya sama. Laporan (`planned`, `missing`, `outdated`, `fixed`, `skipped`, `failed`, `duration_ms`, status) dicatat sebagai `cve_mirror_reconciled`; kegagalan mengunduh `deltaLog.json` dicatat sebagai error, bukan ditelan.
- Service compose `worker-cve` dan antrean `cve` (`cti_worker.queues.QUEUE_CVE`) untuk `cve.mirror_sync`, `cve.mirror_reconcile`, `cve.promote_entry`, dan `cve.mirror_purge`. `cve.enrichment_sweep` tetap di `maintenance`.
- Status run baru `overlap`: `Runner.execute` menolak memulai scraper yang run sebelumnya masih `running` dan lebih muda dari ambang basi (`reap_stale_running`). Berlaku untuk semua scraper; netral di `cti_scraper.health` (bukan sehat, bukan buruk) dan tampil di tabel run.
- Blok "CVE ingest" di halaman Data health (`status` off, red, amber, ok): sync terakhir, reconcile terakhir beserta laporannya, ukuran `pending`. Merah bila sync terakhir lebih tua dari 15 menit; amber bila belum ada reconcile, reconcile terakhir lebih tua dari 2 jam, atau laporan terakhirnya berstatus `error`.

### Diubah
- Jendela pembuatan 30 hari (`SYNC_CREATE_WINDOW`): jalur sync dan reconcile hanya membuat baris `cve_tracker` untuk record yang terbit dalam 30 hari terakhir (`PromoteOutcome.held` menandai kecocokan yang ditahan). Record lama yang cocok tetap memperbarui baris yang sudah ada tetapi tidak membuat baris baru. Jalur riwayat (`cve.promote_entry`, `make promote-cve-mirror --since`) tidak berubah dan tanpa batas. Konsekuensi yang diterima: CVE lama yang CNA-nya baru bulan-bulan kemudian menambahkan produk kita ke `affected` tidak muncul sendiri; analis dapat mempromosikan riwayat entri.
- `github_poc_monitor` dibatasi lebih ketat (menggantikan irisan 600 per run dari 0.8.12): hanya CVE yang terbit dalam 90 hari atau masuk CISA KEV yang dicari, dan tiap run mengambil irisan bergilir paling banyak sekitar 300 (hash crc32 `cve_id` mod `k`, `k = ceil(n / 300)`, menurut jam). Tiap kandidat dicari paling tidak tiap `k` jam (prod: sekitar 5 jam), satu run sekitar 10 menit. Pencarian luas per tahun tidak berubah.
- `tools/ops/deploy.sh` dan `fresh_deploy.sh` menyalakan, menunggu sehat, dan merollback `worker-cve` bersama service lain.
- `docs/CVE_END_TO_END.md`, `docs/ARCHITECTURE.md`, dan `docs/CI_CD.md` menjelaskan reconcile, jendela 30 hari, dan `worker-cve`.

## [0.8.12] - 2026-11-06

**Perbaikan: scraper `github_poc_monitor` tidak lagi memenuhi worker.** Satu run dulu mencari PoC GitHub untuk SEMUA CVE di `cve_tracker` (2.469 di prod, terus bertambah sejak mirror CVE `live`) dengan budget GitHub Search 30/menit, jadi satu run lebih dari 80 menit padahal jadwalnya tiap jam. Run menumpuk, memenuhi keempat slot `worker`, dan pada 6 Nov ingest RSS, tugas maintenance, dan notifikasi berhenti sekitar 5 jam. Tanpa migrasi dan tanpa kunci `.env`.

### Diperbaiki
- `github_poc_monitor`: pencarian targeted (per CVE ter-track) dibatasi 600 per run (sekitar 20 menit). Daftar yang lebih besar dibagi ke beberapa jam berturut-turut menurut crc32 `cve_id`, sehingga tiap CVE tetap dicek, sekali per beberapa jam (prod sekarang: 5 irisan, tiap CVE dicek tiap 5 jam). Daftar sampai 600 CVE dicari semua tiap run, seperti dulu. Pencarian broad (repo `cve-{tahun}-*` dan alert Telegram PoC baru) tidak berubah. Batas 600 ini diganti di 0.8.13 (kandidat 90 hari/KEV, irisan sekitar 300); prod yang naik langsung ke 0.8.13 hanya menjalankan versi 0.8.13.

## [0.8.11] - 2026-11-05

**Indikator (IOC) kini punya siklus hidup: tabel `iocs` berganti nama menjadi `indicators`, tiap indikator punya masa berlaku (`valid_until`) menurut tipe, bisa dicabut (revoked) lewat feedback FP, dan membawa penanda TLP/PAP. Status dihitung, tidak disimpan: active, expired, revoked, atau allowlisted. Aktor, malware, tool, teknik ATT&CK, CVE, campaign, sektor, negara, dan korban ransomware kini masing-masing satu entitas dengan alias dan relasi (P7c-1). Halaman Entities menggantikan TA Room dan ATT&CK DB, dan nama entitas di seluruh aplikasi menjadi chip yang membuka halaman entitasnya (P7c-2). Enrichment kini menyimpan dulu, LLM menyusul (P7g): gateway LLM mati berarti judul menunggu di antrean `enrich_jobs` lalu terproses sendiri, bukan artikel yang diparkir menunggu Replay. Tiap story dan entitas kini punya paket hunting (query SPL Splunk dari template atas IOC dan TTP, plus aturan Sigma dari SigmaHQ menurut ID ATT&CK) (P7e).**
Lima migrasi (`a9e4c7b1d3f6`, `c4f1a8d27b93`, `1387fae00908`, `7a3e91c5d2b4`, `7e3b9c1d5a42`), **tanpa kunci `.env` wajib.** Enam kunci opsional baru dengan default (`INDICATOR__TTL_IP_DAYS=30`, `INDICATOR__TTL_DOMAIN_DAYS=90`, `INDICATOR__TTL_URL_DAYS=90`, `INDICATOR__TTL_EMAIL_DAYS=90`, `ENTITY__ALIAS_SYNC_ENABLED=true`, `SIGMA__SYNC_ENABLED=true`). Tiap sub-proyek sudah diuji di dev sebelum merge (angka per sub-proyek di `docs/prod-upgrade/0.8.11.md`).

**Saat upgrade dari 0.8.10:** `make deploy` (migrasi jalan otomatis; rename tabel instan, id dan baris tetap). Sesudah API naik, bootstrap mengantrekan `indicator.reconcile_validity` sekali (selama sidik jari TTL di `job_state` belum ada atau berubah) untuk mengisi `valid_until`; sampai tugas itu selesai, indikator non-hash terbaca tidak kedaluwarsa. **Query SQL di luar aplikasi yang menyebut `iocs`, `ioc_sources`, `ioc_tags`, `ioc_threat_actors`, atau `ioc_feedback` tetap bisa dibaca lewat view kompatibilitas** (view kompatibilitas deprecated yang bisa ditulis; jangan dipakai di kode baru, akan dihapus di rilis berikutnya); pindahkan ke nama baru. Rute `/api/iocs` tidak berubah. Migrasi `entity_model` (4,35 detik pada salinan data dev) mengganti tabel tautan lama (`article_threat_actors`, `article_malware`, `article_ttps`, `article_cves`, `article_countries`, `article_industries`, `indicator_threat_actors`, `cve_threat_actors`, `cve_ttps`, `ta_watchlist`, `ta_profiles`, `ta_whitelist`) dengan view kompatibilitas bernama sama (tabel aslinya disimpan sebagai `_legacy_*`). Sesudah deploy sehat, berurutan dan dengan persetujuan: sinkron ATT&CK (Entities > tab Techniques, "Sync All Domains"), `python -m cti_core.entity.cli merge-aliases --dry-run > /tmp/galaxy.csv`, review CSV, lalu `--apply` (satu transaksi; kalau gagal karena error DB tidak ada yang tertulis, ulangi). Langkah `cti_enrich.canonicalise_actors` dari 0.8.8 tidak perlu lagi.

### Ditambah
- Model entitas (P7c-1, migrasi `1387fae00908` `entity_model`): tabel `entities` (tipe STIX `intrusion-set`, `malware`, `tool`, `attack-pattern`, `vulnerability`, `campaign`, `identity` untuk sektor dan korban ransomware, `location` untuk negara), `entity_aliases`, `relationships` (SRO STIX dengan provenance `attack`/`analyst`/`ransomware`), `entity_mentions` (satu tabel untuk semua tautan artikel, indikator, dan CVE), `entity_watches`, `entity_profiles`, `reference_snapshots`; jam feed untuk entitas, relasi, dan story. Backfill SQL tanpa jaringan dari ATT&CK, `threat_actor_groups`, kosakata sektor, daftar negara ISO, CVE, data ransomware, dan semua tabel tautan lama. Penulis (persist enrichment, kamus Tier 1, sinkron ATT&CK termasuk campaign, sink ransomware, tag aktor IOC) kini menulis entitas dan sebutan. Kode 0.8.2 dan 0.8.10 tetap bisa menulis lewat view kompatibilitas (diuji dengan kode asli dari tag).
- Perintah `cti-entity merge-aliases` (`python -m cti_core.entity.cli`): menggabungkan entitas aktor dan malware/tool yang menurut cluster MISP Galaxy adalah sinonim, dan menambah sinonim sebagai alias. `--dry-run` (default) menulis rencana sebagai CSV, `--apply` menjalankannya dalam satu transaksi; tiap merge masuk audit log (`system:galaxy`) dan bisa di-Split. Snapshot Galaxy (CC0) ikut sebagai data paket `cti-core`. Salinan data dev: 35 merge, 812 alias baru, 339 dilewati.
- API entitas `/api/entities` dan `/api/relationships` (JWT web): daftar dengan pencarian alias, kursor, dan hitungan sebutan 30/90 hari; detail (tombstone membawa `merged_into_id`); relasi plus entitas yang sering disebut bersama (jendela 365 hari, tanpa pasangan yang sudah punya relasi); story, indikator, CVE, timeline, dan tab ATT&CK (teknik, mitigasi, layer Navigator); buat, ubah, alias, merge (dengan pratinjau), split, suppress, relasi analis (cabut = revoke), watch per klien, dan profil LLM aktor. Izin baru `manage_entities` (admin dan analyst, diperbarui otomatis saat API start); baca `view_ta`, watch `manage_pir`, profil `manage_intel`. Semua penulisan masuk audit log. Endpoint TA dan ATT&CK lama tetap ada sampai P7c-2 (lihat di bawah).
- API mesin untuk graf entitas: scope token baru `intel:read` (token dibuat dengan `scopes`, default tetap `["indicators:read"]`, jadi token lama tidak berubah); feed REST `GET /api/v2/entities` dan `GET /api/v2/relationships` (TLP per token, settle lag 60 detik, kursor); koleksi TAXII kedua `intel` (`c0b7e3d4-2f5a-4e91-8a6d-5b3c9f1e7a20`, judul "Vareon intel") berisi entitas, relasi, report per story (TLP:CLEAR) dan indikator dalam satu urutan feed. Entitas hasil merge dan yang suppressed terbit sebagai `revoked: true`; relasi yang ujungnya di atas TLP token tidak terbit, dan `object_refs` report hanya memuat objek yang terlihat token. Daftar koleksi TAXII hanya menampilkan koleksi yang scope-nya dimiliki token.
- Tugas `entity.alias_sync` (antrean `maintenance`, tiap Minggu 05:00 UTC): mengunduh tiga file MISP Galaxy (threat-actor, ransomware, malpedia), menolak file yang rusak atau menyusut lebih dari 20 % (salinan lama tetap dipakai), menyimpannya di `reference_snapshots`, lalu menjalankan merge alias Galaxy. Merge otomatis baru jalan sesudah `cti-entity merge-aliases --apply` manual pertama (ada baris audit `entity_merge` oleh `system:galaxy`); sebelum itu tugas ini hanya menyimpan snapshot. Tugas ini dan `--apply` juga memindahkan sebutan yang mendarat di entitas yang sudah di-merge (balapan enrichment vs merge) ke entitas tujuannya. Kunci opsional `ENTITY__ALIAS_SYNC_ENABLED` (default `true`) mematikannya.
- Tabel `indicators`, `indicator_sources`, `indicator_tags`, `indicator_threat_actors`, `indicator_feedback` (kolom `ioc_id` menjadi `indicator_id`), plus lima view kompatibilitas dengan nama lama.
- Kolom `valid_from` (diisi dari `first_seen_at`), `valid_until`, `revoked_at`, `revoked_by`, `tlp`, `pap` pada `indicators`, dengan CHECK untuk TLP/PAP dan indeks pada `valid_until`.
- Masa berlaku menurut tipe: IP 30 hari, domain 90, URL 90, email 90, hash tanpa batas. Diisi saat ingest; tugas `indicator.reconcile_validity` (antrean `maintenance`, harian 04:15, dan sekali setelah start API pertama atau saat setting TTL berubah) menyinkronkan baris lama.
- `PATCH /api/iocs/{id}/marking` (`manage_ioc`): atur TLP/PAP indikator. Penanda bawaan per sumber (`ScraperMeta.tlp` dan `.pap`, default `clear`) diturunkan saat ingest.
- Halaman IOC menampilkan status indikator (active, expired, revoked, allowlisted) dan TLP/PAP, dan tombol TP/FP (FP mencabut, TP memulihkan).
- Ekspor STIX IOC membawa `valid_until` dan marking definition TLP 2.0.

- **API mesin (P7b):** token API bercakupan (`indicators:read`, kedaluwarsa opsional, batas TLP, hash disimpan, ditampilkan sekali) yang dikelola admin di halaman Admin (izin baru `manage_api_tokens`); feed REST `GET /api/v2/indicators`; server TAXII 2.1 di `/taxii2/` (satu koleksi, `6f0e1a52-6a43-4f0b-9b8e-2a7c1d9e4b10`). Indikator yang dicabut atau di-allowlist tetap dipublikasikan dengan `revoked: true`. Satu migrasi lagi (`c4f1a8d27b93`: tabel `api_tokens`, kolom `indicators.feed_changed_at` dan `stix_id`, dua trigger yang menjaga jam feed), tanpa kunci `.env` baru.
- nginx membuka `/taxii2/` dan `/api/v2/` ke API (hanya dua jalur itu; jalur API lain tetap di belakang web). Image `nginx` harus dibangun ulang: `make deploy` melakukannya.

- Halaman Entities (P7c-2): `/intelligence/entities` (tab per tipe, pencarian alias, Watched, suppressed, tren sebutan, New entity, layer Navigator, dan kartu sinkron ATT&CK di tab Techniques) dan `/intelligence/entities/[id]` (hero dengan KPI; Overview dengan profil LLM, pratinjau relasi, dan "Often mentioned together"; tab Relationships dengan Make relationship dan Revoke, Stories, Indicators, CVEs, Timeline, ATT&CK; aksi Edit, Aliases, Merge dengan pratinjau, Split dengan Undo merge, dan Suppress). Id yang sudah di-merge dialihkan ke entitas tujuan.
- Chip entitas (`EntityChip`) di Newsroom, dashboard, Exec, risk matrix, early warning, MITRE, IOC, CVE, recap, newsletter, campaign cluster, diamond model, kill chain, geopolitical, dan daftar PIR. API: `GET /api/entities/resolve` (alias, id eksternal, lalu nama; mengikuti merge); `GET /api/entities` menerima `type` dipisah koma dan `identity_class`; `EntityDetail.merged_from`; `entity_id` ditambahkan di `ArticleOut.entities`, TTP hasil inferensi, trending/spike, dan heatmap MITRE (`row_ids`, `ttps[].entity_id`). Field lama tidak berubah.
- Kriteria PIR baru `malware` (entitas malware dan tool, dicocokkan di seluruh sebutan artikel, bukan hanya judul). Form PIR memakai autocomplete entitas (alias yang cocok ditampilkan; teks bebas tetap boleh; kriteria negara disimpan sebagai kode ISO).
- Admin > API tokens: checkbox scope `indicators:read` dan `intel:read`.
- Antrean job enrichment (P7g, migrasi `7a3e91c5d2b4`): tabel `enrich_jobs` memuat pekerjaan LLM yang belum selesai (`classify` = judul yang butuh verdict relevansi, `ttp` = ekstraksi TTP LLM untuk artikel yang sudah tersimpan). Baris dihapus saat selesai; riwayat panggilan tetap di `llm_calls`. Kolom baru `articles.llm_ttp_status` (`pending`, `done`, `skipped`, `failed`; NULL untuk artikel lama). Artikel yang relevansinya sudah diketahui tanpa LLM (Tier 0, pewarisan story, gerbang relevansi) disimpan dan dialert seketika; hanya TTP LLM-nya yang menyusul.
- Tugas `enrich.llm` (antrean `enrich`) menjalankan satu job, dan `enrich.llm_dispatch` (antrean `maintenance`, tiap menit) mengirim job yang jatuh tempo: sampai 20 per putaran, dibatasi sisa ruang antrean `enrich`, dengan lease 15 menit. Job `classify` didahulukan dari `ttp`. Gateway error (5xx, timeout, 429, balasan kosong, 400/401/403/404) dan error DB/jaringan menjadwal ulang job dengan backoff `min(60 menit, 2^percobaan menit)` tanpa batas percobaan; JSON rusak 3 kali atau bug lain membuat job `failed` dan menunggu analis.
- Circuit breaker LLM (`cti_core.llm.breaker`, dihitung dari `llm_calls`, tanpa state Redis dan tanpa kunci `.env`): terbuka sesudah 3 kegagalan `classify`/`ttp` berturut-turut, cooldown `min(30 menit, 2 menit * 2^(n-3))`, lalu half-open mengizinkan satu canary. Saat gateway mati, panggilan LLM turun menjadi beberapa canary, bukan satu per kedatangan ditambah tiap retry.
- API `/api/enrich-jobs`: daftar (filter `kind`, `state`, `search`), `POST /{id}/accept` dan `/reject` (`manage_sources`), `POST /{id}/retry` (`manage_scraper`); `ArticleOut.llm_ttp_status`.
- Web: pil "Enrichment queue" di Newsroom (status, percobaan, umur, error terakhir, probabilitas model; Accept/Reject/Retry), catatan "LLM TTPs pending" di modal artikel, dan blok breaker plus antrean di halaman Data health.
- Alert Telegram memakai ulang `WORKER__ENRICH_FAILURE_ALERT_COOLDOWN_MIN`: "LLM gateway down, N waiting" hanya saat ada job yang menunggu, dan satu alert saat sebuah job menjadi `failed` (termasuk kegagalan permanen `enrich.article`).
- Alat rollback `tools/ops/requeue_enrich_jobs.py` (laporan secara default, `--apply` menulis): mengembalikan job `classify` ke `rejected_articles` (`failure_kind='transient'`) dan menghapus job `ttp` sebelum rollback image.
- Paket hunting (P7e, migrasi `7e3b9c1d5a42` `hunt_packs`, hanya DDL): tabel `sigma_rules` dan `hunt_hypotheses`. Snapshot SigmaHQ `r2026-07-01` (3.302 aturan, lisensi DRL 1.1 dan SOURCE) ikut sebagai data paket `cti-core` dan dimuat bootstrap API bila tabel kosong (start pertama pada tabel kosong sekitar 4 detik; kegagalan dicatat `sigma_bootstrap_failed` dan tidak menghentikan API). Perintah `cti-sigma import ZIP --release TAG` memuat zip rilis SigmaHQ untuk host tanpa akses keluar.
- Tugas `sigma.sync` (antrean `maintenance`, tiap Minggu 03:30): mengambil `releases/latest` SigmaHQ di GitHub dan aset `sigma_all_rules.zip` (timeout 60 detik, batas 20 MB), menolak zip dengan kurang dari 1.000 aturan unik atau kurang dari 80 % dari yang tersimpan (aturan lama tetap dipakai, `last_error` dicatat). Kunci opsional `SIGMA__SYNC_ENABLED` (default `true`) mematikannya. Akses keluar ke `api.github.com`, `github.com`, dan `objects.githubusercontent.com` hanya dipakai tugas ini.
- API paket hunting: `GET /api/hunt-packs/{story|entity}/{id}` (JWT web, `view_ioc`; parameter `include`, `days`, `format=json|zip`) dan `GET /api/v2/hunt-packs/{story|entity}/{id}` (scope token baru `hunt:read`, TLP per token; token lama tidak berubah). Isi: SPL per dataset CIM, aturan Sigma menurut ID teknik ATT&CK, dan zip berisi SPL, Sigma, CSV, serta README atribusi. Hipotesis hunt LLM sesuai permintaan: `GET/POST /api/hunt-packs/{...}/hypothesis` (POST butuh `manage_intel`, tugas LLM `hunt_hypothesis`, audit `hunt_hypothesis_generate`; nilai indikator tidak dikirim ke LLM). Detail error `/api/v2` bertipe dict kini mengisi `details`.
- Web (P7e): tab Hunt di halaman entitas (intrusion-set, malware, tool, campaign, attack-pattern), bagian Hunt di modal artikel Newsroom, panel hipotesis, kartu Sigma di Data health (ok/amber/red), dan scope `hunt:read` di form token API.
- Relevansi PIR dan aset sendiri pada skor prioritas (P7f), tanpa migrasi dan tanpa kunci `.env`: `priority_score` mendapat dua sinyal. `pir_match` bila artikel cocok dengan PIR aktif (filter dan jendela tanggal sama dengan halaman PIR), poin menurut PIR terbaik saja: P1 20, P2 15, P3 10, P4 5. `own_asset` (15) bila judul menyebut nama techstack aktif atau artikel menyebut CVE dengan baris `cve_tracker` non-FP yang `tech`-nya cocok dengan techstack aktif; isi artikel tidak dicari. Skor tetap global (satu angka untuk semua klien), tetapi `score_reasons` hanya menampilkan PIR dan tech milik klien yang meminta, dan tooltip grade menampilkan "PIR match" dan "own asset" beserta judul PIR dan nama tech. Endpoint daftar, detail, dan kredibilitas artikel kini membaca `X-Client-ID` (id klien yang tidak ditugaskan mendapat 403, sama seperti endpoint dashboard). Membuat, mengubah, atau menghapus PIR dan techstack (termasuk target dan toggle aktif) mengantrekan `confidence.recompute_all`; edit exposure dan hosting tidak. Kriteria PIR yang rusak diabaikan, termasuk di alert PIR Telegram dan ekspor docx (PIR yang hanya berisi kriteria rusak kini dianggap tanpa kriteria). Skor artikel lama baru berubah sesudah recompute (`POST /api/articles/confidence/recompute` atau run harian). Dev (5 Nov): 55 artikel cocok PIR #5 (sama persis dengan halaman PIR), 133 artikel `own_asset`, recompute 2.057 artikel 5,9 detik.

### Diubah
- Id STIX indikator kini `uuid5(NAMESPACE_DNS, "tipe:nilai")` tanpa lowercase dan dipakai juga oleh ekspor STIX snapshot dan bundle threat actor, jadi id berubah sekali untuk nilai dengan huruf besar atau spasi di tepi (belum ada pelanggan TAXII). `created`/`modified` STIX kini stabil.
- Feedback FP kini **mencabut** indikator: keluar dari ekspor STIX, statistik IOC, hitungan dashboard, kampanye, hitungan recap, dan antrean enrichment provider, serta tidak lagi dihitung sebagai bukti IOC/artefak pada credibility asesmen P6 dan review sumber (berlaku pada recompute artikel berikutnya). Feedback TP memulihkannya.
- `POST /api/iocs/{id}/feedback` kini butuh izin `manage_ioc`. Peran bawaan `analyst` kini mendapat `manage_ioc` (diperbarui otomatis saat API start), jadi analyst tetap bisa TP/FP, dan juga bisa menghapus IOC serta mengubah allowlist, tag, dan tautan threat actor. Hanya peran kustom tanpa `manage_ioc` yang kehilangan tombol TP/FP.
- `tools/ops/pg_backup.py` memverifikasi tabel `indicators` di samping `iocs` (yang tidak ada dilewati).
- Daftar/detail artikel, PIR, newsletter, campaign, recap, ekspor STIX, crossref, tautan IOC -> TA, newsroom, profil TA, dan laporan tren TA mingguan kini membaca sebutan entitas: nama aktor/malware = nama entitas (alias satu aktor tampil sebagai satu nama), `impacted_industries` = nama tampilan sektor (mis. "Financial Services" untuk "Finance & Insurance"), dan aktor yang di-whitelist (suppressed) tidak tampil lagi. Bentuk respons API tidak berubah.
- Kriteria aktor PIR tetap disimpan sebagai nama, tetapi dicocokkan lewat alias entitas di semua jalur (artikel, crossref CVE/PIR/TA, PIR per campaign; industri juga di artikel dan campaign): PIR "apt36" kini cocok dengan artikel atau CVE yang menyebut "Transparent Tribe".
- Migrasi `7a3e91c5d2b4` memindahkan setiap baris `rejected_articles` ber-`failure_kind` ke `enrich_jobs` sebagai job `classify` (`transient`/`config`/`json` menjadi `pending`, `permanent` menjadi `failed` dengan alasan di `last_error`) lalu menghapusnya. Di prod, baris `[enrichment_failed]` yang diparkir sejak 0.8.2 ikut menjadi job dan terkuras sendiri sesudah gateway sehat. Sesudahnya `rejected_articles` hanya berisi penolakan klasifikasi.
- `enrich.article` tidak lagi memanggil LLM: ia menyiapkan artikel (fetch, story, Tier 0/gerbang relevansi) dan memasukkan job `classify` bila verdict LLM dibutuhkan. Retry Celery hanya tersisa untuk error DB/jaringan.
- Ekstraksi TTP LLM tidak menimpa sebutan TTP buatan analis atau data lama; ia hanya menggabungkan hasil LLM dengan sebutan lain lewat aturan `merge_ttps` yang sama.
- Blok `parked` di Data health menjadi `queue` (status breaker plus hitungan job); angka kegagalan kini potret job `failed` menurut waktu pembuatan job, bukan waktu kegagalan.
- Laporan harian: total "scraped" tidak lagi menghitung item yang gagal; job pending dan failed menjadi baris potret terpisah.

### Dihapus

- `enrich.auto_replay`, modul `cti_core.enrich_replay`, `tools/ops/replay_failed_enrichment.py` beserta target `make replay-failed-enrichment`, dan helper `send_enrich_task`: tidak ada lagi yang perlu diputar ulang.
- `POST /api/filtered-articles/{id}/replay` dan filter `kind=failed` (pil "Failed enrichment" digantikan "Enrichment queue"). Kolom `failure_kind`, `auto_replay_count`, dan `last_auto_replay_at` pada `rejected_articles` dibiarkan tak terpakai (dibersihkan di rilis lain).

### Diperbaiki
- Balasan LLM TTP yang memuat teknik tanpa `technique_id` atau `technique_name` tidak lagi membuat job `ttp` gagal (artikel tertahan "LLM TTPs pending"); entri yang tidak lengkap dibuang.

### Catatan perilaku
- **Dihapus (P7c-2):** halaman TA Room dan ATT&CK DB; `/intelligence/threat-actor-room` kini dialihkan permanen ke tab Actors dan `/intelligence/attack-db` ke tab Techniques. Endpoint yang dihapus: `GET/POST /api/ta/groups`, `DELETE /api/ta/groups/{group_id}`, `GET /api/ta/whitelist`, `DELETE /api/ta/whitelist/{name}`, `GET/POST /api/ta/watchlist`, `DELETE /api/ta/watchlist/{name}`, `GET /api/ta/{actor}/timeline`, `GET /api/ta/profile/{name}`, `POST /api/ta/profile/generate`, serta `GET /api/attack/techniques`, `/techniques/{attack_id}`, `/tactics`, `/tactics/distinct`, `/mitigations`, `/groups`, `/groups/{group_id}`, `/software`, `/software/{software_id}`. Tetap ada: `/api/ta/stats`, `/api/ta/watchlist-names`, `/api/ta/watchlist/navigator-layer`, `/api/attack/status`, `/api/attack/sync`, `/api/attack/sync/{domain_key}`, `/api/attack/navigator-layer`. Skrip luar yang memanggil rute yang dihapus harus pindah ke `/api/entities`. Tanpa migrasi dan tanpa kunci `.env` baru di P7c-2.
- Feed "Critical CVE" di Exec kini menautkan CVE ke halaman entitasnya (dulu `/cve`). Di kartu CVE dashboard dan leaderboard TA, chip membuka halaman entitas sedangkan bar atau baris tetap membawa navigasi lama.
- Cross-reference PIR (`crossref`) masih mencocokkan PIR hanya lewat aktor; kriteria `malware` berlaku di daftar artikel PIR dan PIR per campaign.
- **Alias satu aktor atau malware kini dihitung satu** (disengaja): dashboard, leaderboard, hasil PIR, recap, newsletter, dan laporan tren TA. Watchlist "apt36" dan "Transparent tribe" menjadi satu entitas yang di-watch. Salinan data dev: 316 aktor bersebutan sesudah migrasi, 282 sesudah `merge-aliases --apply`.
- `industry_unspecified` di dashboard kini menghitung artikel **tanpa sebutan sektor** (dulu: artikel berlabel "General"); label "General" dihapus migrasi, jadi angkanya naik.
- Industri tampil sebagai nama sektor ("Financial Services" untuk "Finance & Insurance"; "Cloud Services" dan "Information Technology & Software" sama-sama "Technology"), dan aktor yang suppressed (whitelist) disembunyikan di semua tempat.
- Whitelist (Suppress di halaman entitas, dulu TA Room "delete group", atau baris whitelist seed/migrasi) kini men-suppress **seluruh entitas**: semua alias dan sebutan lamanya ikut tersembunyi (tidak dihapus; unsuppress memulihkan).
- Sumbu bulan dashboard Exec kini juga memuat bulan tanpa industri.
- Di API v1, `source` TTP dan `industry_source` menampilkan `llm` untuk metode sebutan di luar himpunan nilai v1 (mis. `legacy`), sama dengan default kolom lama (Ruling 28).
- Watch, profil, atau whitelist untuk nama yang belum dikenal kini membuat entitas `intrusion-set` bersumber `analyst`.
- Kamus Tier 1 hanya memakai alias ATT&CK, Galaxy, analis, dan nama `threat_actor_groups`; nama aktor yang cuma dikenal dari data lama atau grup ransomware (mis. "Payload") tetap jadi entitas tapi tidak dicocokkan di teks artikel.
- Ekspor STIX artikel dan bundle threat actor berubah: stub `threat-actor` dari nama aktor kini objek `intrusion-set` dengan id entitas (sama dengan TAXII `intel`); `x_tactic` tidak lagi ada pada teknik yang berasal dari entitas; `external_references` `mitre-attack` hanya muncul untuk entitas bersumber ATT&CK; objek `marking-definition` TLP ikut di bundle.
- `python -m cti_enrich.canonicalise_actors` digantikan migrasi `entity_model` dan `cti-entity merge-aliases`: kini hanya mencetak bahwa ia digantikan dan tidak menulis apa pun.
- Rollback kode ke 0.8.2/0.8.10 tanpa downgrade DB aman lewat view kompatibilitas; penghapusan watchlist/whitelist lama memakai ejaan alias tidak menemukan barisnya (view menampilkan nama entitas), dan cabang keyword industri `add_tier1` 0.8.10 tidak pernah jalan (label "General" sudah tidak ada).
- Antara migrasi dan run pertama tugas reconcile (beberapa menit sesudah start API), indikator non-hash terbaca tidak kedaluwarsa. Belum ada konsumen yang memakai masa berlaku sebelum P7b.
- Rollback kode tidak memerlukan downgrade DB (trigger feed dan tabel `api_tokens` tidak dibaca kode lama, tidak berbahaya): kode 0.8.10 dan 0.8.2 sama-sama terbukti jalan terhadap skema 0.8.11 lewat view kompatibilitas (target auto-rollback prod adalah 0.8.2); revoke dan TLP/PAP yang diset sesudah upgrade tidak dihormati kode lama. Baris `valid_until` NULL dari kode lama diisi reconcile harian (04:15) atau reconcile manual.
- Panel antrean FP di dashboard Exec: tombol TP/FP hanya tampil bagi pemegang `manage_ioc` (analyst, admin, superadmin); FP di sana kini mencabut indikator.
- Downgrade menghapus view dan kolom baru lalu mengembalikan nama tabel; revoke dan penanda TLP/PAP hilang.
- Judul yang butuh verdict LLM menunggu selama gateway mati (tanpa batas percobaan); karena itu follow-up story yang leadnya menunggu juga menunggu. Pil "Enrichment queue" dan alert Telegram membuatnya terlihat, dan analis bisa Accept/Reject manual.
- `input_text` disimpan per job pending (puluhan KB), dihapus saat job selesai. Breaker hanya melihat panggilan `classify`/`ttp`; kegagalan recap atau profil TA tidak membukanya.
- Rollback image ke versi lama memerlukan `uv run python tools/ops/requeue_enrich_jobs.py --apply` dari checkout host sebelum `enrich.auto_replay` lama bisa menguras antrean; job `ttp` yang pending dibuang (artikel tetap membawa TTP Tier 1).
- Paket hunting (P7e): aturan Sigma dibatasi 5 per teknik secara default (parameter `sigma_per_technique`, `0` = semua; `counts.sigma_total` = jumlah sebelum batas, `sigma_count` per teknik tetap penuh; zip mengikuti batas yang sama). Parameter tidak valid di `/api/v2/hunt-packs` mengembalikan 422. Entitas jangkar yang suppressed memberi 404, dan target `attack-pattern` yang suppressed tidak ikut. Indikator entitas dari artikel tanpa story memakai tanggal artikel. Tingkat teknik `primary` = metode explicit/keyword/analyst; `llm` dan metode lain (mis. `legacy`) masuk tingkat `llm`.
- Rollback P7e: kode lama tidak membaca tabel `sigma_rules` dan `hunt_hypotheses` (aman dibiarkan); downgrade menghapus keduanya.

## [0.8.10] - 2026-10-28

**Confidence artikel kini Admiralty murni per artikel: reliability A-F dari grade sumber, credibility 1-6 dihitung per artikel dari jumlah sumber di story, sumber primer vs agregator, dan artefak teknis (CVE, IOC tidak disuppress, TTP explicit). Skor terpisah, `priority_score`, menambahkan sinyal (insiden terkonfirmasi, KEV/PoC, TTP, aktor, korroborasi) tanpa batas atas dan dipakai untuk urutan "Perlu dibaca" dengan satu artikel per story.**
Satu migrasi aditif (`d7a3e1b94c52`), **tanpa kunci `.env` baru.** Replay 1.546 artikel dev: nilai priority terbanyak memegang 16,9% artikel (sebelumnya 245 artikel tepat di 100), 10% teratas tersebar di 33 nilai berbeda (sebelumnya 95-100), dan muncul 11 kode Admiralty berbeda.

**Saat upgrade dari 0.8.9:** `make deploy` (migrasi jalan otomatis; kolom baru nullable, migrasi tidak mengisi data). Setelah API naik, bootstrap mengantrekan `confidence.recompute_all` sekali selama masih ada artikel yang belum dinilai (`credibility` NULL), jadi setiap artikel dinilai ulang sekali tanpa langkah manual. **Arti angka confidence berubah dan umumnya turun**: kini selalu 10-90 (skala STIX 2.1, A/1 = 90, B/2 = 70, C/3 = 50, D/4 = 30, E/5 = 10, F/6 = 50), bukan lagi grade sumber plus bonus. Override confidence analis (P2) tetap berlaku. Dashboard "Perlu dibaca" dan bagian depan Newsroom kini menampilkan satu artikel per story (badge "+N sumber" menunjukkan sisanya), sehingga gelombang seperti PHP2Shell tidak lagi memenuhi 10 teratas.

### Ditambah
- Fungsi murni `cti_core.confidence.assess`: satu rumus untuk persist dan semua recompute. Credibility: 1 untuk sumber KEV atau 3+ sumber dengan artefak, 2 untuk 2 sumber atau sumber primer (`kev`, `advisory`, `vendor_research`, `exploit`) dengan artefak, 3 untuk primer atau artefak atau 2 sumber, 4 untuk satu agregator tanpa artefak, 6 bila sumber belum punya grade (reliability `F`); 5 hanya lewat override analis. TTP LLM dan keyword tidak dihitung sebagai artefak.
- Kolom `articles.reliability_grade`, `credibility`, `priority_score` (indeks) dan `score_reasons` (alasan credibility dan rincian poin priority), serta `source_reliability_entries.content_kind` yang diisi dari registry scraper setiap API start.
- Poin priority: insiden terkonfirmasi +25, KEV +15 (atau PoC +8), +3 per TTP explicit/LLM (maks 12), aktor +8, +4 per sumber tambahan di story (maks 16).
- Tugas `confidence.refresh_stories` (tiap 10 menit, antrean `maintenance`): menilai ulang anggota story yang berubah sejak run sukses terakhir (watermark di Redis), karena credibility anggota lama naik saat sumber baru bergabung. `confidence.recompute_all` kini juga terjadwal harian (03:20) untuk menangkap perubahan KEV/PoC, suppress IOC dan `content_kind`.
- `ArticleOut`: `reliability_grade`, `credibility`, `priority_score`, `score_reasons`; `admiralty_code` kini kode **artikel**, bukan kode sumber.
- `PUT /api/articles/{id}/credibility` (`manage_intel`): set atau hapus override credibility (1-6) dengan catatan, tercatat di audit log.
- `GET /api/sr/review` dan `POST /api/sr/entries/{id}/confirm` (`manage_sources`): setiap grade `default` dengan statistik 30 hari (artikel, persentase ditolak, persentase berartefak, story multi-sumber yang dipimpin, persentase FP IOC) dan saran grade (tidak pernah A; kosong bila kurang dari 10 artikel); konfirmasi menjadikannya grade analis dan menghitung ulang artikel bila grade berubah.
- Tab "Needs review" di halaman Source reliability, dengan tombol Confirm (grade sekarang atau saran) dan Edit.
- Chip grade `C1 · P131` (warna dari reliability, alasan di tooltip) kini juga muncul di baris daftar Newsroom dan modal artikel; modal artikel punya bagian "Why this grade" dan pilihan override credibility untuk pengguna `manage_intel`.
- Fixture replay `tests/fixtures/confidence_replay/dev_2026-10.csv` (fakta per artikel dev, tanpa judul/URL) dan test yang menjaga target sebaran skor.

### Diubah
- Confidence artikel tidak lagi grade sumber plus bonus TTP/aktor (`compute_score` dibuang); bonus pindah ke `priority_score`.
- `sort=priority` mengurutkan `priority_score desc`, satu artikel per story (`total` menghitung baris yang sudah digabung); `confirmed_incident` bukan lagi kunci pertama (masuk sebagai +25). `sort=recent` dan daftar lain tidak berubah.
- Kandidat recap mingguan diurutkan berdasarkan `priority_score`, tanpa penggabungan story.
- Form entri Source reliability tidak lagi menanyakan credibility; `credibility_code` dan `admiralty_code` sumber tetap disimpan untuk pembaca lama tetapi tidak dipakai untuk skor.

### Catatan perilaku
- Ranking newsletter memberi poin hanya di atas confidence 50, jadi lebih sedikit artikel yang mendapatkannya; ini disengaja.
- Anggota lama sebuah story paling lama 10 menit tertinggal sebelum credibility dan priority-nya ikut naik.
- Lookup KEV yang gagal saat persist dianggap `kev = poc = false`; recompute harian membetulkannya.

## [0.8.9] - 2026-10-26

**Model lokal kini menilai relevansi tiap artikel dari judulnya: artikel yang jelas berita ancaman (p >= 0,85) melewati panggilan LLM classify, sisanya tetap ke LLM. Model berlatih sendiri tiap minggu dari label instance itu, mulai dari mode shadow, dan gate menyala/mati otomatis dari kesepakatan terukur dengan LLM.**
Satu migrasi (`c4f1a9d27e6b`), tanpa kunci `.env` baru. Evaluasi pada label prod (2.112 judul unik, embedder asli): holdout 14 hari band 54,5% dengan kesepakatan 98,1%, CV 5-fold band 52,2% dengan kesepakatan 97,6% (ambang 0,85). Perkiraan: sekitar 42% panggilan classify berkurang (band x (1 - sampel audit 20%)).

**Saat upgrade dari 0.8.8:** `make deploy` (migrasi jalan otomatis). Model pertama dilatih sendiri dalam satu jam setelah worker naik, atau paling lama 24 jam kemudian bila percobaan itu dilewati atau ditolak (pemicu latih ulang punya cooldown 24 jam; tugas `relevance.evaluate` tiap jam memicunya bila belum ada model aktif; pelatihan rutin Minggu 02:00 lokal). Instance dengan label kurang dari 1.000 judul (atau kurang dari 100 per kelas) mencatat run `skipped` beserta alasannya. Model mulai dari shadow dan baru menyala sendiri setelah 200 judul dalam 14 hari menunjukkan kesepakatan >= 95%. Untuk menahan gate tetap mati di prod, isi `RELEVANCE__MODE=shadow` di `.env` prod sebelum deploy. `STORY__EMBEDDING_SIMILARITY` tetap 0 (aturan embedding story mati) sampai diaktifkan. Image `worker-nlp` kini mengunduh model (unduhan sekitar 90 MB, sekitar 88 MB di disk) dari huggingface.co saat build (bukan saat jalan).
Catatan dev: `.env` dev sengaja memakai `RELEVANCE__GATE_MIN_AGREEMENT=0.94` (label dev dari model gratis lebih berisik; model pertama dev 94,89% ditolak di 0,95). **Jangan salin baris itu ke prod**: prod tetap default 0,95. Detail di `docs/LLM_ASSIST_REDESIGN.md` bagian "P5 on dev".

### Ditambah
- Tabel `relevance_models` (artefak model, metrik holdout, status `active`/`retired`/`rejected`, gate state) dan repository-nya.
- Model tiga kelas (`reject`, `best_practice`, `threat_news`) dari TF-IDF kata dan karakter plus embedding MiniLM, dilatih dari `articles` dan `rejected_articles` (override analis berlaku, judul di-dedup, keputusan gate/Tier 0, warisan story dan baris gagal tidak jadi label).
- Tugas `relevance.train` (mingguan) dan `relevance.evaluate` (tiap jam): gate menyala di 200 judul dengan kesepakatan >= 95%, mati di bawah 92% pada 50 sampel audit, dengan alert Telegram untuk perubahan dan pelatihan yang ditolak.
- Gate relevansi di pipeline: keputusan `gated` melewati classify, vonis insiden dan korban datang dari aturan Tier 1, 20% sampel audit (deterministik dari hash URL) tetap memanggil LLM, dan hasilnya dicatat di `raw_enrichment.relevance`. Gagal apa pun jatuh ke LLM classify.
- Mode `RELEVANCE__MODE` (`auto`, `shadow`, `off`) dan pengaturan `RELEVANCE__*` lain (semua punya default).
- Aturan judul berbasis embedding untuk story dedup, opsional lewat `STORY__EMBEDDING_SIMILARITY` (default 0). Replay fixture pada 0,8: 194 follow-up.
- Bagian "Relevance model" di Data health (model aktif, mode, status gate, kesepakatan band dan audit, panggilan classify yang dihindari 24 jam dan 7 hari).
- Alat evaluasi `tools/eval/relevance_eval.py` (holdout 14 hari + CV 5-fold pada ekspor label).

### Diubah
- Image `worker-nlp` membawa model embedding MiniLM (unduhan sekitar 90 MB, sekitar 88 MB di disk) dan memuatnya dengan `local_files_only`; model tidak pernah diunduh saat jalan.
- CI smoke import di dalam image ikut memuat model, sehingga model yang hilang menggagalkan build, bukan deploy.

## [0.8.8] - 2026-10-25

**Setiap artikel yang diterima kini melewati Tier 1 deterministik (tanpa LLM) yang mengekstrak aktor, malware, TTP dan industri dari teks penuh, lengkap dengan label asal datanya (kecuali artikel best practice: hanya malware dan industri, tanpa TTP dan tanpa aktor tersimpan).**
Satu migrasi (`b8e2c4a6d1f3`), **tanpa kunci `.env` baru.** LLM classify dan TTP tetap jalan; Tier 1 hanya melengkapi.

**Saat upgrade dari 0.8.7:** `make deploy` (migrasi jalan otomatis). Artikel lama tidak berubah sendiri. Untuk mengisi artikel yang sudah ada,
jalankan manual `python -m cti_enrich.backfill_tier1 [--since YYYY-MM-DD] [--limit N] [--sleep S] [--dry-run]` (hanya menambah baris,
tanpa LLM, aman diulang). Untuk menyatukan nama aktor lama berbentuk alias dengan nama kanonik, jalankan manual
`python -m cti_enrich.canonicalise_actors` (dry-run, di-rollback) lalu `python -m cti_enrich.canonicalise_actors --apply`. Aman diulang.

### Ditambah
- Aktor dan malware dicari di teks penuh lewat kamus ATT&CK + `threat_actor_groups`, alias dipetakan ke nama kanonik, dengan aturan kata
  konteks untuk nama yang berupa kata umum.
- Nama utilitas Windows dari ATT&CK (at, cmd, net, dst.) hanya cocok sebagai `<nama>.exe`, dan nama kata-umum butuh kata konteks.
- TTP keyword tidak memberi bonus confidence. Rule keyword T1078 dan "powershell" polos dibuang setelah evaluasi.
- TTP explicit dari ID `T####` di teks, dan TTP keyword dari peta ~60 teknik. Gabungan per ID: explicit > llm > keyword.
- Industri dari taksonomi kata kunci, hanya dipakai saat LLM cuma memberi "General".
- Rule confirmed-incident berjalan shadow (hasilnya di `raw_enrichment`, belum memengaruhi perilaku).
- Label sumber: `article_ttps.source` dan `evidence`, `article_threat_actors.source`, `article_industries.source`, serta tabel baru `article_malware`.
- `GET /api/articles/{id}/inferred-ttps` (dihitung saat dibaca dari relasi ATT&CK aktor dan malware artikel).
- Parameter `ttp_source` pada daftar artikel dan heatmap MITRE.
- Modal artikel menampilkan asal tiap TTP, malware, dan TTP inferred.
- Alat evaluasi `tools/eval/tier1_eval.py`.
- `python -m cti_enrich.canonicalise_actors [--apply]`: perintah sekali jalan yang mengganti nama alias lama ke nama kanonik di
  `article_threat_actors`, `ta_watchlist`, `ta_profiles` dan daftar aktor di kriteria PIR, lalu mencetak jumlah per `lama -> baru`, supaya
  satu aktor tidak tampil sebagai dua seri (mis. "Midnight blizzard" dan "Apt29"). Baris alias yang nama kanoniknya sudah ada di
  artikel/watchlist client/PIR yang sama digabung (dihapus). Bila dua profil TA jatuh ke nama yang sama, profil dengan `generated_at`
  terbaru dipertahankan dan sisanya dihapus (namanya dicetak).

### Diubah
- Aktor dicari di teks penuh, jadi sebagian artikel baru pindah dari "Global Article" ke "TA Group Article", dan alert Telegram mendapat
  baris "Related Threat Actor".
- TTP keyword ikut tampil di baris TTP alert.
- Industri dari keyword bisa memicu penanda OT.
- Tagging tweet X Intel tidak berubah (nama, urutan daftar, dan nama kata umum seperti "Akira" tetap ditandai tanpa kata konteks).

### Catatan perilaku
- Confidence artikel baru lebih sering naik: aktor Tier 1 dari teks penuh memberi bonus aktor, dan TTP explicit ikut dihitung (juga di
  artikel Tier 0 dan follow-up story yang sebelumnya 0). Recompute confidence memakai aturan yang sama (TTP keyword tanpa bonus).
- Aturan kata konteks berlaku untuk SETIAP nama satu kata yang hanya dikenal dari `threat_actor_groups`, bukan hanya kata umum: judul
  "ShinyHunters members ..." tanpa kata konteks tidak lagi menandai aktor.
- Perubahan `threat_actor_groups` / `ta_whitelist` dari UI baru berlaku ke artikel paling lambat 1 jam per proses worker (cache kamus).
- Nama aktor lama berbentuk alias (mis. "Lazarus") tetap apa adanya; artikel baru memakai nama kanonik ATT&CK ("Lazarus group"), jadi
  seri bisa terpecah sampai `canonicalise_actors --apply` dijalankan. Backfill tidak menambah nama kanonik bila alias yang sama sudah ada
  di artikel.
- `canonicalise_actors` hanya mengubah nama yang di kamus Tier 1 berjenis aktor; nama di luar kamus, nama yang dikenal sebagai
  malware/tool (mis. "Qilin"), `raw_enrichment`, `cve_threat_actors` dan `ioc_threat_actors` tidak disentuh. Beda huruf besar saja tidak
  dianggap alias. Ukuran per 2026-10-25: prod 7 baris artikel (6 nama), dev 4 baris; satu profil TA ("apt36" -> "Transparent tribe").
- Watchlist/profil yang ditambahkan nanti dengan nama alias tetap tidak cocok dengan artikel baru berbentuk kanonik; perintah ini hanya
  membereskan data yang sudah ada.

## [0.8.7] - 2026-10-25

**Artikel yang membahas peristiwa yang sama dikelompokkan jadi satu "cerita" (story) saat ingest, dan artikel lanjutan memakai ulang
klasifikasi artikel pertama tanpa memanggil LLM.** Satu migrasi, **tanpa kunci `.env` baru** (semua `STORY__*` punya default).

**Saat upgrade dari 0.8.6:** `make deploy` (migrasi jalan otomatis). Untuk mematikan fitur ini: `STORY__ENABLED=false` lalu restart
worker; pipeline kembali persis seperti 0.8.6 (classify sebelum fetch, tanpa tulisan ke `stories`).
- Cerita lama tidak terbentuk sendiri. Untuk mengelompokkan artikel yang sudah ada, hitung dulu dengan
  `python -m cti_enrich.story_backfill --dry-run` (hanya menghitung lalu rollback), lalu jalankan tanpa `--dry-run`
  (opsional `--since YYYY-MM-DD`). Backfill hanya menulis `stories`, `story_id` dan `story_match`; tanpa LLM, tanpa alert, dan aman
  diulang.

### Ditambah
- Tabel `stories` serta kolom `articles.story_id` dan `articles.story_match` (`lead`, `cve`, `title_exact`, `title`).
- Pencocok cerita deterministik: CVE yang sama (paling banyak 5 CVE kunci, minimal 50% overlap; bila seri, cerita dengan anggota
  lebih banyak lalu id terkecil), judul identik dari sumber mana pun, atau judul mirip (TF-IDF >= 0.5) dari sumber lain. Kata periode
  seperti "report", "weekly", "Q3" atau nama bulan tidak dihitung, dan CVE yang berbeda memveto kecocokan judul. Jendela 72 jam, umur
  cerita maksimum 7 hari.
- Badge "+N sumber" pada kartu artikel (menuju daftar artikel dengan filter `story_id`); di detail artikel lanjutan ada keterangan
  klasifikasi diwarisi dari artikel pertama.
- `GET /api/articles?story_id=` dan field `story` / `classify_inherited_from` pada artikel.
- Data health: cerita baru, artikel lanjutan, persentase klasifikasi diwarisi, dan perkiraan panggilan LLM yang dihemat (24 jam dan 7 hari).
- Task harian `story.purge_empty` (antrean `maintenance`) menghapus cerita kosong yang lebih tua dari `STORY__MAX_AGE_DAYS`.
- Pengaturan `STORY__ENABLED`, `STORY__WINDOW_HOURS`, `STORY__MAX_AGE_DAYS`, `STORY__MAX_KEY_CVES`, `STORY__CVE_OVERLAP`,
  `STORY__TITLE_SIMILARITY`.

### Diubah
- Dengan `STORY__ENABLED=true`, `fetch_text` jalan sebelum classify (untuk membaca CVE dari isi artikel); artikel yang ditolak classify
  kini juga ikut mengunduh teksnya.
- Artikel lanjutan mewarisi klasifikasi artikel pertama dan melewati classify serta ekstraksi TTP; ringkasan, IOC, skor, routing dan
  alert tetap per artikel. TTP tidak disalin ke artikel lanjutan.
- Sumber Tier 0 (`default_relevance="always"`) ikut bergabung ke cerita tetapi tidak pernah mengisi atau mewarisi klasifikasi.
- Artikel pertama yang ditolak classify tidak menghapus ceritanya; hanya purge harian yang membuang cerita kosong.
- Replay pada snapshot dev (1.401 artikel): 171 artikel lanjutan; gelombang PHP2Shell 24 artikel jadi satu cerita, NetScaler 15,
  Atlassian 9.
- `scikit-learn` jadi dependensi eksplisit `cti-enrich` (sudah ada di `uv.lock` lewat `cti-api`, tidak ada paket baru).

## [0.8.6] - 2026-10-25

**Sumber terstruktur tidak lagi melewati LLM, IOC disimpan dalam bentuk kanonik, allowlist menandai (bukan membuang) IOC infrastruktur,
dan skor artikel kini berasal dari grade sumber.** Tiga migrasi, **tanpa kunci `.env` baru.**

**Saat upgrade dari 0.8.5:** `make deploy` (migrasi jalan otomatis; deploy mengambil backup Postgres lebih dulu, dan penggabungan
IOC kanonik **tidak bisa dibatalkan**, jadi backup itu satu-satunya jalan mundur).
- IOC bertipe CVE dipindahkan dari tabel `iocs` ke tabel baru `article_cves`.
- Allowlist sekarang menandai IOC (`auto_suppressed`, alasan `allowlist:<tipe>:<entri> (infrastructure-abuse)`), tidak membuangnya.
- Grade bawaan sumber muncul di halaman Source reliability.
- Semua skor artikel dihitung ulang sekali setelah start pertama (task `confidence.recompute_all`). Bila broker mati saat start,
  jalankan `POST /api/articles/confidence/recompute` manual.
- Sebelum deploy ke prod, cek `SELECT count(*) FROM articles WHERE overrides ? 'confidence_score'`: baris di situ mempertahankan
  skor lamanya sebagai override analis. Catat hasilnya saja; perbaikannya dijalankan sesudah deploy (lihat di bawah).
- Sesudah deploy, cek:
  - bila hitungan di atas > 0: semua `overrides.confidence_score` yang ada ditulis mesin oleh recompute lama (tidak ada UI analis
    yang menulisnya), jadi jalankan `UPDATE articles SET overrides = overrides - 'confidence_score' WHERE overrides ?
    'confidence_score'`, lalu `POST /api/articles/confidence/recompute`. **Hanya sesudah 0.8.6 live**: di 0.8.5 POST itu menulis
    `overrides.confidence_score` untuk SETIAP artikel, jadi menjalankannya sebelum deploy justru mengunci semua skor;
  - baris log `confidence_recompute_all` muncul; bila tidak, jalankan `POST /api/articles/confidence/recompute` manual (worker lama
    bisa membuang task itu selama `up -d`);
  - `SELECT count(*) FROM iocs WHERE type='cve'` = 0; bila tidak, jalankan ulang `DELETE FROM iocs WHERE type = 'cve'`.

### Ditambah
- `ScraperMeta.content_kind` dan `default_relevance`: sumber terstruktur (`cisa_kev`, `exploitdb`, `cis`) melewati classify LLM dan
  ekstraksi TTP.
- Tabel `article_cves` (artikel ke CVE), menggantikan IOC bertipe CVE.
- Seed allowlist 124 domain infrastruktur yang sering disalahgunakan (tanpa layanan subdomain-per-tenant; URL dengan path tidak
  pernah ditandai).
- Grade Admiralty bawaan per `content_kind` (`origin` = `default` atau `analyst`); chip skor di UI, misalnya "B2 · 72".
- Parameter `GET /api/iocs?include_suppressed=` dan filter "suppressed" di tabel IOC.

### Diubah
- Nilai IOC disimpan kanonik (refang, huruf kecil; path dan query URL dipertahankan); web menampilkannya dalam bentuk defanged.
- IOC yang ditandai allowlist keluar dari ekspor STIX, statistik, kampanye, hitungan recap, dan antrean false positive.
- Skor confidence artikel = grade sumber + bonus TTP/actor, bukan lagi self-rating LLM.
- `threat_feed_entries` ikut dikanonikalkan.

## [0.8.5] - 2026-10-24

**Setiap panggilan LLM sekarang tercatat, artikel yang parkir karena gangguan LLM diputar ulang otomatis, dan beberapa prompt yang
menyatakan hal di luar data diperbaiki.** Satu migrasi, dua entri beat baru, **tanpa kunci `.env` baru.**

**Saat upgrade dari 0.8.4:** `make deploy` (migrasi jalan dulu, lalu `beat` restart karena ada dua entri beat baru:
`enrich.auto_replay` dan `llm.purge_calls`). Migrasi membuat tabel `llm_calls` dan menambah dua kolom di `rejected_articles`;
baris `permanent` lama yang berasal dari BadRequest/NotFound/Authentication/PermissionDenied otomatis menjadi `config`. Baris
`config` yang parkir akan mulai diputar ulang otomatis setelah deploy (canary dulu, lalu batch bila model sehat).
Token input task `ttp` naik sekitar 3x karena TTP sekarang membaca sampai 6.000 karakter teks artikel, bukan ringkasan
2.000 karakter.

### Ditambah
- Tabel `llm_calls`: log tiap panggilan LLM (nama task, model, versi prompt, token, latensi, status `ok`/`empty`/`error`).
  Dihapus otomatis setelah 90 hari.
- Data health punya bagian LLM: status model, artikel yang parkir, dan pemakaian token per task (24 jam dan 7 hari).
- Auto-replay artikel parkir tiap 10 menit: satu artikel canary bila status model belum diketahui, batch sampai 20 bila model
  sehat, maksimal 3 percobaan dengan backoff, dan alert Telegram hanya untuk artikel yang diposting dalam 24 jam terakhir.

### Diubah
- Error konfigurasi gateway (400/401/403/404) langsung diparkir sebagai `config`, tidak dihitung sebagai kegagalan artikel
  permanen.
- Prompt classify lebih ringkas dan murah, dengan contoh batas kasus.
- Enam panggilan LLM yang balasannya di-parse sebagai JSON sekarang memakai JSON mode.

### Diperbaiki
- Ekstraksi TTP hanya menyimpan TTP yang bukti kutipannya ditemukan di teks lengkap artikel.
- Metadata newsletter tidak lagi mengarang isi yang tidak ada di data.
- Profil threat actor disusun dari data ATT&CK, bukan tebakan model.
- Exec brief membedakan berita ancaman dari insiden yang terkonfirmasi.
- Email CVE memakai field hasil hitungan, bukan diminta dikarang ulang oleh model.

## [0.8.4] - 2026-10-24

**Permission role sekarang benar-benar ditegakkan per endpoint, dan data antar-client tidak lagi bocor.** Sebelumnya 26 permission
disimpan di role tetapi tidak ada endpoint yang mengeceknya. **Tanpa migrasi, tanpa kunci `.env` baru, dan tanpa entri beat baru.**

**Saat upgrade dari 0.8.3:** deploy biasa (`make deploy`); image `api` dan `web` berubah. Role sistem (`superadmin`, `admin`,
`analyst`) diperbarui otomatis saat `api` start. **Custom role** perlu ditambah `manage_cve` dan `view_ops` lewat Admin kalau
penggunanya masih harus bisa ack/ticket CVE dan membuka Scrapers/Data health.

### Ditambah
- `GET /api/auth/me` dan respons login membawa `permissions` (permission efektif role user). Web memakainya untuk menyembunyikan
  tombol yang tidak boleh dipakai role tersebut: generate recap/brief/profil TA, kirim newsletter dan email CVE, sync ATT&CK,
  edit grup/whitelist TA, source reliability, IOC (hapus, allowlist, tautan aktor), akun X, aksi Scrapers, Restore/Replay
  artikel, aksi CVE/tech/paket, PIR/RFI, export, dan bagian Admin.

### Diubah
- Setiap endpoint `/api` sekarang mensyaratkan permission. Endpoint yang dulu terbuka untuk semua user login sekarang ditolak
  `403 Missing permission: ...` bila role-nya tidak punya izin itu. Untuk role **analyst** artinya: tidak bisa lagi mengirim/
  resend newsletter, mengirim email CVE, generate recap/exec brief/profil TA (LLM), mengubah grup/whitelist TA, sync ATT&CK, atau
  mengubah source reliability. Analyst tetap bisa membaca semua halaman, triase CVE, PIR/RFI, watchlist TA, feedback IOC, mindmap,
  dan override verdict scorecard recap.
- Permission baru: `manage_cve` (ack, ticket, FP CVE, tech yang dimonitor, paket) dan `view_ops` (Scrapers, Data health).
- `X-Client-ID` untuk client yang bukan milik user sekarang ditolak `403`, bukan diam-diam diganti ke client pertama user. Web
  membuang header itu di proxy dan mengembalikan client aktif ke client milik user setelah login.

### Diperbaiki
- Halaman Exec tidak lagi kosong (403 "Role preview is admin-only") untuk non-admin yang memakai browser bekas admin: pilihan
  "Role preview" yang tersimpan di browser hanya dikirim oleh admin.
- `GET /api/crossref/{cve,pir,ta}`, `GET /api/stix/pirs`, dan mindmap PIR tidak lagi menampilkan PIR dan CVE yang di-track client
  lain. PIR milik client lain dijawab `404`.

## [0.8.3] - 2026-10-24

**Angka di Dashboard, Exec, CVE, Recap, dan Newsroom sekarang sesuai datanya** (hasil audit UI vs data, `docs/UI_DATA_AUDIT.md`).
**Tanpa migrasi, tanpa kunci `.env` baru, dan tanpa entri beat baru.**

**Saat upgrade dari 0.8.2:** deploy biasa (`make deploy`); image `api`, `web`, dan worker berubah (scraper RSS dan enrichment).
Data lama tidak dikoreksi otomatis: artikel yang sudah tersimpan tetap memakai tanggal scrape, aktor "Cobalt strike", dan judul lamanya.

### Diubah
- Toggle "Incidents only" di Dashboard dan Exec berganti nama jadi **"Threat news only"** (isinya memang berita ancaman, bukan
  insiden terkonfirmasi). Kartu utama Exec dinamai sesuai filter aktif, dan brief Dashboard ikut toggle yang sama
  (`GET /api/dashboard/attention` menerima `incident_only`).
- "CVE kritis terbuka" dan KEV terbuka memakai definisi backlog CVE Dashboard: ticket Not Affected, Risk Accepted, dan yang sudah
  selesai tidak lagi dihitung. Sub-label KEV menyebut "semua severity".
- Rating MTTA di CVE Dashboard jadi **Backlog** bila kurang dari separuh CVE di baris itu sudah di-acknowledge.
- Tren "naik tajam" dan topik aktif tidak lagi menandai "baru"/persen bila periode pembanding hampir kosong; respons trending dan
  topik membawa `baseline_reliable`.
- Scraper RSS memakai tanggal dari feed (`pubDate`, Atom `published`/`updated`, `dc:date`), bukan waktu scrape. Sebelumnya 61 scraper
  memakai waktu scrape, sehingga postingan lama tampil sebagai berita baru.
- Nama yang menurut ATT&CK adalah software (mis. Cobalt Strike) tidak lagi dicatat sebagai threat actor, dan nama terpanjang
  dicocokkan lebih dulu.
- Judul artikel dibersihkan saat ingest: entity HTML di-decode, judul berupa nama berkas dari repo GitHub jadi kalimat.

### Diperbaiki
- Recap yang dibalas kosong oleh model tidak lagi disimpan (HTTP 502, recap lama tetap), dan recap kosong tidak lagi ditandai
  "Grounding check: nothing was dropped".
- Brief Dashboard tidak lagi membandingkan insiden dengan periode lalu yang hampir kosong ("naik 37400%"); aturannya sama dengan
  kartu KPI.
- Korban ransomware tanpa negara di peta Dashboard diberi nama "Negara tidak diketahui".
- X Intel memberi peringatan bila kolektor tweet diam lebih dari 72 jam. Data health menulis "Newest IOC extracted", bukan "sighting".

## [0.8.2] - 2026-10-24

**Redesain Login, Dashboard, dan Newsroom.** Login punya panel brand, Dashboard jadi peta sinyal dunia dengan brief dan daftar
prioritas, Newsroom jadi halaman depan berita utama dengan topik aktif dan rubrik. **Tanpa migrasi, tanpa kunci `.env` baru, dan
tanpa entri beat baru.**

**Saat upgrade dari 0.8.0:** deploy biasa (`make deploy`); image `api` dan `web` berubah. `beat` dan worker tidak perlu restart.

### Ditambah
- **Login baru**: panel brand dengan peta titik dekoratif. Peta ini murni hiasan dan tidak memuat data apa pun sebelum login.
- **Dashboard baru**: peta sinyal dunia, brief dengan tiga aksi, daftar *perlu dibaca*, topik yang *naik tajam*, ransomware,
  CVE exposure, dan konteks klien.
- **Newsroom baru**: berita utama, topik aktif, rubrik, dan panel samping.
- Endpoint `GET /api/dashboard/{map,attention,trending,ransomware,cve-exposure}` dan `GET /api/newsroom/topics`.
- `GET /api/articles` menerima parameter `sort`, `ttp`, dan `confirmed_only`; `GET /api/newsroom/topics` juga menerima
  `confirmed_only`.
- Artikel di respons API membawa field baru `confirmed_incident`.

### Diubah
- Timeline `GET /api/dashboard` sekarang membawa `incidents`.

## [0.8.1] - 2026-10-24

**Perbaikan: user dengan lebih dari satu client tidak lagi ter-logout sendiri.** **Tanpa migrasi, tanpa kunci `.env` baru, dan
tanpa entri beat baru.**

**Saat upgrade dari 0.8.0:** deploy biasa (`make deploy`); hanya image `api` yang berubah.

### Diperbaiki
- **`GET /api/auth/me` kadang 500 untuk user dengan >1 client**: data client dimuat dengan `asyncio.gather` di satu sesi
  database, padahal SQLAlchemy melarang operasi konkuren di satu sesi (`InvalidRequestError: ... concurrent operations are not
  permitted`). Web menganggap 500 itu sebagai sesi habis lalu me-logout user. Sekarang client dimuat berurutan; bentuk respons
  (`client_countries`, `clients_map`) tidak berubah. Ada test regresi baru (`test_me_multiple_clients`).

## [0.8.0] - 2026-10-23

**Halaman baru Data health, dan Dashboard serta `/scrapers` tidak lagi menampilkan angka atau status yang menyesatkan** (ROADMAP #24,
PR-B), plus **retheme web ke token tema** (fokus keyboard yang terlihat, tanpa warna literal). **Tanpa migrasi, tanpa kunci `.env`
baru, dan tanpa entri beat baru.**

**Saat upgrade dari 0.7.4:** deploy biasa (`make deploy`); image `api` dan `web` berubah. `beat` dan worker tidak perlu restart.

### Ditambah
- **Halaman Data health** (`/data-health`, menu baru di antara Scrapers dan Admin): empat bagian dalam satu layar. *Pipeline*
  (heartbeat scheduler, jumlah scraper per status, scraper yang perlu perhatian beserta alasannya); *Enrichment* (gagal 24 jam dan
  7 hari beserta rasionya, artikel yang menunggu replay, kegagalan terakhir, kedalaman antrian `enrich` vs batas backpressure);
  *Source freshness* (artikel, tweet X Intel beserta status `monitor_x`, IOC, cek CVE, sync ATT&CK); *Coverage* (artikel yang punya
  negara/aktor/teknik, dan IOC per tipe yang sudah dicek provider reputasi). Ambang warnanya ditulis di "How to read this page".
- **`GET /api/data-health`** (semua user login, cache 60 detik per proses). Kesegaran CVE dan ATT&CK tetap dari
  `/api/cve/freshness` dan `/api/attack/status`.
- `/scrapers`: legenda status ("What the statuses mean"), kolom **Error** di tab Runs (stage, tipe, dan pesan singkat; traceback
  tidak pernah ditampilkan) dan durasi yang terbaca ("12.4 s"), serta ikon centang/silang dengan teks pembaca layar di tab Items
  (dulu sel kosong).

### Diubah
- **Delta Dashboard mengikuti aturan Exec**: bila kurang dari separuh hari periode sebelumnya punya artikel, kartu menulis "no
  prior-period data" alih-alih "+316" (`DashboardStats.prev_period_reliable`).
- **Scraper DISABLED punya alasan**: siapa yang mematikan (admin, default kode, atau digantikan mirror CVE) dan alasan admin
  (`ScraperListItem.disabled_by`, `paused_reason`). Chip "Needs attention" menampilkan alasannya, bukan hanya di tooltip.
- **Retheme ke token**: band "Need Attention", scrim dialog, dan warna amber/emerald lama memakai token tema (`bg-hero`,
  `bg-overlay`, ...); cincin fokus keyboard `ring-focus` (3.0-3.9:1, dulu 2.2-2.6:1); ukuran huruf literal (`text-[13px]`, 68 tempat)
  jadi skala `text-xs`/`text-2xs`. Kartu tweet bisa dibuka dengan keyboard (Enter/Spasi).
- `build_scraper_health` dan status scheduler pindah ke `cti_api.services.scraper_health` (dipakai `/api/scraper/health` dan
  `/api/data-health`); perilaku `/api/scraper/health` tidak berubah.

### Diperbaiki
- **`/scrapers` tidak lagi menulis "ok" saat data kesehatan belum datang atau gagal**: statusnya skeleton saat memuat dan UNKNOWN
  bila gagal.
- **Dashboard**: statistik Threat Actor yang gagal dimuat tidak lagi menghilangkan semua kartu KPI artikel.
- Teks peringatan amber 1.9:1 di atas beige dan track skor yang tak terlihat di mode terang (retheme).
- Alert geopolitik di Campaign Clusters punya ikon (dulu glyph kosong) dengan teks pembaca layar.

### Diketahui / belum dikerjakan
- Halaman Data health dan perubahan `/scrapers` belum dicek visual di dev atau prod; baru di stack lokal.
- Tautan dari Data health ke Newsroom membuka Newsroom biasa; Newsroom belum membaca parameter URL, jadi tab "Filtered Articles >
  Failed enrichment" dibuka manual.

## [0.7.4] - 2026-10-21

**Satu artikel tidak lagi muncul dua kali di Telegram, dan satu thread yang rusak tidak lagi menghentikan alert ke topik lain.** Di prod
(14 hari sampai 2026-10-21), 30 dari 657 artikel yang lewat `route()` dikirim dengan teks yang persis sama ke dua thread: `ot` (pre-check
industri OT) dan topik hasil cascade. **Tidak ada migrasi dan tidak ada kunci `.env` baru.**

**Saat upgrade dari 0.7.3:** deploy biasa (`make deploy`) dan restart `worker-nlp` supaya kode routing yang baru terpakai. Di sisi
konfigurasi, 40 dari 46 artikel `global` dalam 24 jam gagal dikirim dengan `Message thread not found`: entri `global` di
`TELEGRAM__THREAD_IDS` menunjuk thread yang sudah tidak ada. Perbaiki ID-nya (halaman Third-party Keys atau `.env`). Artikel yang
terlewat sudah tersimpan, tetapi alert-nya tidak akan dikirim ulang.

### Diubah
- **Pre-check OT tidak lagi mengirim ke topik `ot`.** Artikel yang industrinya kena OT (`critical infrastructure`, `energy & utilities`,
  dst.) sekarang dikirim SEKALI ke topik hasil cascade, dengan satu baris penanda `OT-relevant: Yes (...)` di pesan. Cabang cascade
  `ot_status` (artikel OT sungguhan) tetap ke `ot`, sekali, tanpa penanda. `news_type` tidak berubah. Alert tweet tidak diubah (tweet OT
  tetap ke `ot` dan `feed_twitter`).

### Diperbaiki
- **`route_alerts` mengirim ke tiap topik sekali dan tidak berhenti di topik pertama yang gagal.** Topik kembar dibuang. Kalau satu
  thread error, topik sisanya tetap dicoba, kegagalannya dicatat (`alert_send_failed` beserta nama topiknya), lalu error pertama
  di-raise seperti sebelumnya, jadi penanganan di pipeline tidak berubah.

## [0.7.3] - 2026-10-21

**Perbaikan keamanan hasil audit dan restyle Dashboard serta Newsroom.** Tanpa migrasi dan tanpa kunci `.env` baru. Satu perubahan
perilaku API: `GET /api/ta/watchlist/navigator-layer` kini wajib login.

**Saat upgrade dari 0.7.2:** deploy biasa (`make deploy`). Perbaikan `fetch_text` dan alert Telegram berjalan di worker, jadi restart
semua worker; container `web` ikut dibangun ulang untuk restyle.

### Diperbaiki
- **Scoping tenant di watchlist Threat Actor**: `GET /api/ta/watchlist-names`, `POST /api/ta/watchlist`, dan
  `GET /api/ta/watchlist/navigator-layer` memakai client milik akun (`effective_client_id`), sehingga header `X-Client-ID` milik
  client lain diabaikan.
- **`navigator-layer` tidak lagi publik**: wajib login (header `Authorization`). Tombol "Open in ATT&CK Navigator" di panel watchlist
  memakai endpoint ini; fetch lintas-situs dari Navigator eksternal tidak membawa token.
- **`fetch_text` hanya mengambil http(s) ke alamat publik**: URL dari feed tidak lagi bisa menjangkau host internal (loopback,
  service compose, metadata cloud).
- **Alert Telegram di-escape**: judul, URL, industri, TTP, aktor, dan negara di-`html.escape` sebelum dikirim dengan `parse_mode`
  HTML. Judul feed bertag seperti `<redacted>` membuat Telegram menolak pesan dan alert hilang diam-diam.

### Diubah
- **Dashboard**: angka utama punya hierarki (`StatBox` prop `emphasis`), label section menampilkan cakupan data, bar chart satu warna
  data, dan skeleton seukuran grid.
- **Newsroom**: panel tanpa titik berwarna dan judulnya `<h2>`, tombol refresh berikon dengan `aria-label`, kartu artikel berupa
  `<button>` (bisa difokus, Enter membuka), filter berlabel, dan `aria-label` pada filter ransomware.

### Diketahui / belum dikerjakan
- Guard `fetch_text` belum mengecek redirect dan DNS rebinding.
- Halaman `/exec` memakai komponen yang sama dengan restyle ini tetapi belum dicek visual di terang dan gelap.
- Tombol Navigator di panel watchlist kini mengarah ke endpoint wajib login, sama seperti dua tombol Navigator lain; perlu diputuskan
  apakah itu perilaku yang diinginkan.

## [0.7.2] - 2026-10-21

**Artikel yang gagal diproses tidak lagi hilang diam-diam, dan status scraper tidak lagi berbohong** (ROADMAP #24, PR-A). Di dev,
101 artikel hilang dalam sehari karena model LLM salah (`Unsupported model`) tanpa alert maupun jalan pulang, dan `github_poc_monitor`
gagal 4 item tiap jam (558 item dalam 7 hari) sementara `/scrapers` menampilkannya OK. **Ada satu migrasi baru (kolom nullable),
tiga kunci `.env` baru yang opsional, dan satu tool ops baru.**

**Saat upgrade dari 0.7.1:** deploy biasa (`make deploy`): migrasi `b7e4c1a9d256` menambah `rejected_articles.failure_kind` dan mengisinya
dari baris lama lewat service `migrate`. Restart `beat` dan semua worker (jadwal beat dibangun saat import dan ada dua task
pemeliharaan baru; kunci `.env` baru punya default, jadi tidak ada yang wajib diisi sebelum deploy). Sesudah memastikan LLM-nya sehat,
artikel yang sudah gagal dikirim ulang dengan `make replay-failed-enrichment` (laporan saja), lalu `ARGS='--apply'`.

### Ditambah
- **`rejected_articles.failure_kind`** (`transient`, `json`, `permanent`; kosong = ditolak klasifikasi) menggantikan penanda teks
  `[enrichment_failed]` yang tidak bisa difilter. Awalan itu tetap ditulis satu rilis agar worker lama tetap terbaca.
- **Alert Telegram saat enrichment gagal final** ke topik `scraper_health` yang sudah ada: satu pesan per jendela
  `WORKER__ENRICH_FAILURE_ALERT_COOLDOWN_MIN` (60), berisi kelas error dan jumlah artikel yang menunggu replay.
- **Replay**: `make replay-failed-enrichment` (`tools/ops/replay_failed_enrichment.py`, laporan saja tanpa `--apply`, `--rate`,
  cek kedalaman antrian tiap kiriman, melewati URL yang sudah jadi artikel dan stub "Manually Restored") dan tombol **Replay** admin
  di Newsroom. Replay senyap: artikel disimpan tanpa alert Telegram (`--alerts` untuk menyalakannya).
- **Tab Newsroom "Filtered Articles"** dengan dua sub-tab, "Not cyber-related" dan "Failed enrichment", menampilkan alasan dan jenis
  kegagalan. API: `GET /api/filtered-articles?kind=unrelated|failed|all`, `POST /api/filtered-articles/{id}/replay` (admin, masuk
  audit log).
- **Reaper dan purge `scraper_runs`**: `scraper.reap_stale_runs` (tiap 30 menit) menutup run `running` yang yatim lebih dari
  `WORKER__SCRAPER_RUN_STALE_HOURS` (2) sebagai `timeout`; `scraper.purge_old_runs` (03:05 UTC) menghapus riwayat lebih tua dari
  `WORKER__SCRAPER_RUN_RETENTION_DAYS` (90, tidak pernah di bawah retensi `scraper_items`).
- `GET /api/scraper/health` membawa `reason`, `items_failed_last`, `consecutive_failing`, dan `last_success_at` per scraper.

### Diperbaiki
- **Respons LLM 200 tanpa `choices`** (model `openrouter/free`) di-retry seperti 5xx. Sebelumnya `TypeError` tidak di-retry dan 3 artikel
  hilang di prod (20-21 Okt: cybersecnews, qualys, wiz).
- **Run scraper dengan item gagal tidak lagi `ok`**: statusnya `partial` dan scraper `degraded` dengan alasan; baris `running`
  dilewati saat menilai kesehatan. Setup run yang gagal menutup run sebagai `fetch_error` (dulu run nyangkut `running` selamanya).
- **Digest Telegram `scraper_health`** menyertakan alasan dan tidak mengulang daftar masalah yang sama dalam
  `WORKER__SCRAPER_HEALTH_REPEAT_MIN` (240); daftar yang berubah langsung terkirim.
- **Tombol Restore** menolak baris yang gagal di-enrich (409): ia hanya membuat artikel tanpa enrichment dan stub itu memblokir replay.
  Teks lama di Newsroom yang menjanjikan "re-queue through NLP pipeline" dihapus.
- `celery_task_id`, `worker`, dan `attempt` pada `scraper_runs` kini terisi (dulu kosong di semua baris, retry tampil `attempt=1`).
- Pesan error enrichment di-scrub dari secret SEBELUM dipotong 300 karakter, bukan sesudahnya.

### Diketahui / belum dikerjakan
- Halaman **Data health**, delta Dashboard yang tidak menyesatkan, dan alasan DISABLED di `/scrapers` menyusul di PR-B (ROADMAP #24).
- Indeks `scraper_runs (scraper_id, started_at)` dan retensi tabel lain belum dikerjakan: di skala sekarang query terlama 22 ms.

## [0.7.1] - 2026-10-17

**Redesain tampilan web dan perbaikan aksesibilitas hasil audit visual.** Hanya frontend (`apps/web`): tanpa migrasi, tanpa kunci
`.env` baru, tanpa perubahan API. Deploy biasa (`make deploy`); hanya container `web` yang berubah.

### Diubah
- Header halaman seragam (judul besar, deskripsi, slot aksi) di semua halaman, dan judul tab per halaman
  ("CVE Tracker · Vareon Intelligence").
- Kartu memakai satu gaya (`surface-raised`: bayangan bertinta burgundy + garis tipis); panel KPI dashboard jadi satu panel,
  grid dashboard asimetris (peta 8/4, timeline 7/5, TTP 7/5), dan angka KPI memakai pemisah ribuan.
- Sidebar bisa diciutkan jadi icon rail (opsional, default tetap terbuka, pilihan tersimpan di browser, tooltip + keyboard).
- Ukuran teks data `text-xs` 12px → 13px. Di bawah 640px tombol, input, select, dan nav utama setinggi 44px.
- Nilai data (IOC, CVE/TTP ID, ID dan jadwal scraper, IP audit, 4 karakter key) memakai IBM Plex Mono. Sebelumnya `font-mono`
  ternyata Google Sans Flex (proporsional) di 582 tempat.
- Tab pil jadi komponen `TabPills` (role tab, navigasi panah kiri/kanan); `/intelligence` jadi `<nav>` dengan `aria-current`.
- Delta KPI dengan pembanding kecil (< 10) menampilkan selisih absolut ("+316") alih-alih persen ekstrem ("▲ 28400%").

### Ditambah
- Skip-link "Skip to content", skeleton shell saat sesi dimuat, dan halaman 404 / error / login bermerek.

### Diperbaiki
- Kontras mode terang (WCAG AA): Risk Matrix (87 elemen), IOC (73), Newsroom (20), X Intel (14), Exec (9), Admin (5), Scrapers (4),
  Recap (1). Token teks-di-atas-tint baru (`--primary-text`, `--success-text`, dst.); heatmap Exec membatasi alfa tint.
- Teks dialog Changelog dan Executive Brief tidak lagi putih di atas beige di mode terang (`prose-invert`).
- Input date/number (19), checkbox baris CVE, dan tombol hapus IOC kini punya nama untuk pembaca layar; 404, error, dan login punya
  landmark `<main>`; heading IOC tidak lagi melompat h1 → h3.
- Target sentuh minimal 24px; scrollbar horizontal nav mobile tidak lagi tampil sebagai pil abu-abu; kolom Summary tabel CVE tidak
  menyempit di mobile; `100vh` → `100dvh` (bug viewport iOS Safari).

## [0.7.0] - 2026-10-16

**Key third-party bisa diganti dari UI admin, tanpa restart** (ROADMAP #23). Halaman baru **Admin > Third-party Keys**
(khusus superadmin) mengelola key LLM, Telegram, Microsoft Graph, NVD, GitHub, twitterapi.io, X, OTX, AbuseIPDB, dan VirusTotal:
disimpan terenkripsi di database dan berlaku di semua proses dalam sekitar 30 detik, tanpa restart atau rebuild. Secret level
deployment (database, Redis, JWT/session, OIDC) tetap di `.env`. **Ada satu migrasi baru, dua kunci `.env` baru yang opsional,
dan satu dependensi langsung baru (`cryptography`, sebelumnya hanya ikut transitif). Tanpa `SECRETS_ENCRYPTION_KEYS` fiturnya
mati dan perilaku sama persis seperti 0.6.2.**

**Saat upgrade dari 0.6.2:** deploy biasa (`make deploy`): migrasi `a3f81c2d9b47` (tabel `runtime_secrets`, baru dan kosong) jalan
lewat service `migrate`. Untuk MENGAKTIFKAN fiturnya: bikin master key (`python -c "from cryptography.fernet import Fernet;
print(Fernet.generate_key().decode())"`), taruh di `.env` host sebagai `SECRETS_ENCRYPTION_KEYS`, simpan salinannya TERPISAH dari
backup database, lalu restart api dan semua worker sekali supaya memuatnya. Sesudah itu key diganti dari halaman, tanpa restart.
`SECRETS_LLM_URL_ALLOWED_HOSTS` hanya perlu diisi kalau mau memakai gateway LLM kustom dari halaman (di luar `dev` URL kustom
ditolak kecuali hostnya terdaftar). Nilai key di `.env` tetap jadi cadangan: samakan dengan key yang aktif atau kosongkan, jangan
biarkan key yang sudah dicabut di sana.

### Ditambah
- **Halaman Third-party Keys** (`/admin/users`, hanya superadmin): status per provider (sumber: override admin, `.env`, atau kosong;
  empat karakter terakhir key; hasil tes terakhir), tombol **Test**, **Edit**, dan **Revert to .env**. Nilai key tidak pernah
  dikirim balik dari server. Edit dan revert meminta password akun yang sedang login. Key baru diprobe ke vendor SEBELUM disimpan:
  key salah ketik ditolak dan tidak ada yang tersimpan. API: `GET /api/secrets`, `PUT` dan `DELETE /api/secrets/{provider}`,
  `POST /api/secrets/{provider}/test` (batas 5 tulis dan 10 tes per menit per user, cooldown 30 detik per provider untuk
  AbuseIPDB, VirusTotal, dan OTX karena tiap tes memakai kuotanya; audit `secret_set`, `secret_clear`, `secret_test`,
  `secret_set_rejected`, `secret_reauth_failed` tanpa nilai secret). Tulis dan hapus pada satu provider diserialisasi dengan
  advisory lock, dan kirim ulang nilai yang sama tidak memakai kuota vendor.
- **Tabel `runtime_secrets` dan `effective_settings()`**: satu blob Fernet per provider berisi semua field override, terikat ke
  provider dan scope; pengganti `get_settings()` di konsumen key (Runner scraper, klien LLM, Telegram, Graph, enrichment IOC).
  Gagal baca database tidak menghidupkan lagi key yang sudah dicabut: override terakhir yang sehat tetap dipakai dan dicoba ulang
  tiap 10 detik. Override `llm` selalu satu paket (provider, model, url).
- **Probe baru**: Graph (cukup meminta token, tidak membuat email), serta AbuseIPDB, VirusTotal, dan OTX (satu lookup `8.8.8.8`
  lewat kode produksi, jadi tes memakai satu lookup dari kuota provider itu).

### Diubah
- **Ganti password (`POST /api/auth/change-password`) sekarang dibatasi**: 5 kegagalan dalam 15 menit memberi 429 dan MENCABUT semua
  sesi akun itu (penghitungnya dipakai bersama konfirmasi password di Third-party Keys). Sebelumnya endpoint ini menerima tebakan
  password tanpa batas dari pemegang cookie sesi, yang sekarang bisa dipakai untuk mengonfirmasi perubahan key.
- Galat validasi 422 di `/api/secrets` tidak lagi memuat `input` (body request): bawaan FastAPI memantulkan key yang baru
  diketik dan password konfirmasi.
- Probe OTX memakai `GET /api/v1/users/me` (endpoint lookup indikatornya publik, jadi key salah pun lolos). 429 dari NVD, GitHub,
  twitterapi.io, dan X di probe sekarang NOTE (key diterima tapi kena batas), bukan FAIL; semua exception probe jadi
  `FAIL "probe error (<tipe>)"`, bukan 500.
- Probe `tools/ops/check_secrets.py` pindah ke `cti_api.services.secret_probes` (halaman admin memakai kode yang sama). CLI-nya
  berperilaku sama dan tetap hanya membaca `.env`.
- Engine sync memakai `connect_timeout` 5 detik (berlaku untuk semua koneksi sync, termasuk Celery) supaya host database yang tidak
  menjawab tidak membekukan event loop API.
- `Settings` memakai `hide_input_in_errors`: galat validasi tidak lagi mencetak potongan nilai secret. Log `httpx` diturunkan ke
  WARNING karena token bot Telegram ada di path URL-nya.

### Diperbaiki
- Daftar penyamaran secret di pesan error (`rejected_articles`, log) tidak mencakup `X__BEARER_TOKEN`, OTX, AbuseIPDB, dan
  VirusTotal; sekarang diturunkan dari satu registry, memuat nilai `.env` dan override, serta master key.

## [0.6.2] - 2026-10-16

**Dashboard utama dan Exec lebih informatif**: perbaikan angka yang menyesatkan di prod. Penyebabnya dua: 62% artikel berlabel
industri "General" (bukan sektor, tapi selalu jadi baris teratas), dan datanya baru ±4 minggu (3 artikel sebelum 21 Sep), jadi
periode pembanding kosong dan lonjakan ingestion terbaca sebagai lonjakan ancaman. **Tanpa migrasi, tanpa kunci `.env` baru,
tanpa dependensi baru, dan tanpa entri beat baru.**

**Saat upgrade dari 0.6.1:** deploy biasa (bangun ulang image api dan web). Tidak ada migrasi dan `beat` tidak perlu restart.

### Ditambah
- **Dashboard utama**: selector periode (7/30/90 hari atau semua) dan "Incidents only"; kartu KPI **Confirmed Incidents**;
  delta vs periode sebelumnya di Total Articles dan Confirmed Incidents; catatan penyebut di chart ("27 of 138 articles name a
  country"; negara, aktor, dan TTP hanya ada di sebagian artikel); cap "Updated" (hasil di-cache 15 menit per proses).
  `GET /api/dashboard` menerima `days` dan `incident_only` (bawaan tetap semua waktu dan semua tipe) dan mengembalikan
  `confirmed_incidents`, `prev_total_articles`, `prev_confirmed_incidents`, `coverage`, `industry_unspecified`, `generated_at`.
- **Exec**: `prev_period_reliable` (periode pembanding dianggap andal bila minimal separuh harinya punya artikel),
  `sector_unspecified`, `risk_volume_only`, dan `pending_fp_total` di payload; total antrean FP tampil ("Showing 20 of N pending").

### Diubah
- **"General" tidak lagi dihitung sebagai sektor**: keluar dari "Top Targeted Industries" dan band "Need Attention" di dashboard
  utama, serta dari Sector Risk Matrix, Highest-Risk Sector, Sector Trend, heatmap, Sector x Actor, dan spike di Exec. Jumlahnya
  dicatat ("N articles with no specific sector"). Konsekuensi: `top_sectors` di payload Exec, yang juga dipakai ringkasan
  Executive Brief, tidak lagi memuat "General".
- **Exec, delta dan NEW/REC**: bila periode sebelumnya kosong atau jarang, KPI menulis "no prior-period data" (dulu "—" di 90 hari
  dan "↑32767%" di 30 hari) dan penanda NEW/REC aktor disembunyikan (CSV: `n/a`).
- **Exec, risk score dan TA velocity** hanya memakai bulan riwayat dengan minimal 30 insiden. Selama belum ada dua bulan seperti itu,
  skor = volume saja (ada catatan di UI); komponen trend dan spike menyala sendiri sesudahnya. Untuk data yang sudah matang
  gating ini tidak mengubah hasil (selain efek "General" keluar dari peringkat).
- **Band "Need Attention"**: "Risk Score" (selalu 50/100 di jendela 30 hari) diganti jumlah insiden sektor teratas; "Open CVE
  Critical" jadi "Critical CVEs (CVSS >= 9)" karena hitungannya tidak memfilter ack atau status.
- Label: "Threat Actors Tracked" jadi "Threat Actors in News"; Exec "Active Spikes" menghitung sektor unik dan tidak lagi mengklaim
  "statistically significant" (ambang z >= 1.5); "Critical CVE Feed" jadi "KEV CVE Feed" (isinya memang hanya KEV); "verified by
  GPT-4o" jadi "verified by LLM"; catatan bahwa panel CVE di Exec tidak ikut periode; pesan panel kosong tidak lagi "feature
  pending".

### Diperbaiki
- Exec "Active Sectors" tidak lagi mentok di 8 (dulu `len(top_sectors)`, sedangkan pembandingnya tanpa batas, jadi trennya timpang).
- Kartu KPI dengan nilai teks panjang (nama sektor) tidak lagi kepotong.

### Diketahui / belum dikerjakan
- Belum dilihat di dev atau prod; dicek di stack lokal dengan data sintetik berbentuk prod.
- Drill-down dari chart ke Newsroom dan panel "confirmed incident terbaru" belum ada (Newsroom belum membaca parameter URL).
- Nama aktor belum dinormalisasi ("Cobalt strike" itu tool, bukan aktor). "Critical" punya dua definisi: band dashboard utama
  memakai CVSS >= 9, Exec memakai `cve_severity`.
- Yang tercatat di 0.6.1 tetap berlaku (penyebab HTTP 400 OTX belum diketahui, ambang verdict OTX agresif).

## [0.6.1] - 2026-10-16

Perbaikan hasil pemeriksaan prod untuk 0.6.0: **enrichment OTX macet di 45 dari 60 run** dalam 16 jam karena IOC yang ditolak
provider dengan HTTP 400. **Tanpa migrasi, tanpa kunci `.env` baru, tanpa dependensi baru, dan tanpa entri beat baru.**

**Saat upgrade dari 0.6.0:**
1. Deploy biasa (bangun ulang image api dan worker). Tidak ada migrasi.
2. Sesudah deploy, IOC yang ditolak provider tampil sebagai kartu `unknown` dengan `raw.skipped` berawalan "rejected by provider".
   Untuk melihat nilai mana yang ditolak (penyebab 400-nya belum diketahui):

   ```sql
   select i.id, i.type, left(i.value, 80) as value, p ->> 'key' as provider, p -> 'raw' ->> 'skipped' as reason
   from iocs i, jsonb_array_elements(i.enrichment -> 'providers') p
   where p -> 'raw' ->> 'skipped' like 'rejected by provider%';
   ```
3. Backlog OTX (3.076 IOC tanpa kartu per 2026-10-16) kini terkejar normal, 25 per run dan empat run per jam.

### Diperbaiki
- **Enrichment IOC berhenti oleh IOC yang ditolak provider** (#4): IOC yang gagal tidak mendapat kartu, jadi dipilih ulang di kepala
  antrean tiap run, dan tiga yang begitu menghentikan seluruh provider untuk run itu (log:
  `ioc_enrich_failed provider=otx status=400`). Error 4xx selain 401/403/429 kini disimpan sebagai kartu `unknown` ("rejected by
  provider (HTTP 400)") dan baru dicek ulang sesudah TTL provider (AbuseIPDB 3 hari, OTX 7, VirusTotal 30), serta tidak dihitung
  sebagai kegagalan beruntun. Lima penolakan beruntun tanpa satu keberhasilan menghentikan provider itu di run tersebut: kalau
  semua permintaan ditolak, yang salah bentuk permintaan kita, dan kartu `unknown` berumur TTL tidak boleh ditulis untuk seluruh
  IOC. 5xx, jaringan putus, dan respons aneh tetap tanpa kartu dan dicoba lagi di run berikutnya.

### Diubah
- Log `ioc_enrich_failed` memuat `ioc_id` dan `ioc_type` (cukup untuk menemukan IOC-nya di DB); nilai IOC dan pesan exception tetap
  tidak dicatat. Ringkasan run `ioc.enrich_pending` mendapat kunci `rejected`, dan `stopped` bisa bernilai `consecutive_rejections`.
- Dokumentasi: `docs/ROADMAP.md` mendapat kolom Status per item (Done, Live, Mostly done, Open, Parked, Dropped, Superseded) dan fakta prod
  per 2026-10-16; `docs/ARCHITECTURE.md` 3.7 memuat penanganan penolakan.

### Diketahui / belum dikerjakan
- **Penyebab HTTP 400 dari OTX belum diketahui**: nilai yang gagal tidak dicatat sebelum ini. Tiga IOC dari kepala antrean yang
  dicoba langsung ke endpoint publik OTX (satu IPv4, dua domain) dijawab normal, jadi kemungkinan bukan mereka.
- **Ambang verdict OTX** (tiga pulse atau lebih = malicious) tampak agresif: 151 dari 453 kartu OTX di prod (33%) berstatus
  `malicious`. Nilai awal, konstanta di `ioc_providers.py`; belum diubah.
- Yang tercatat di 0.6.0 tetap berlaku (verdict belum memengaruhi `confidence_score`, urlscan/GreyNoise/Shodan belum ada, panel dashboard
  belum dilihat di browser, cutover #19 belum dijalankan).

## [0.6.0] - 2026-10-15

**Enrichment reputasi IOC** (ROADMAP #4: AbuseIPDB, VirusTotal, OTX), **tiga panel baru di Dashboard CVE** (#17), dan
beberapa perbaikan kebenaran data dari #20. **Tanpa migrasi dan tanpa dependensi baru**; ada **kunci `.env` baru yang
opsional** (kosong = provider mati, jadi `.env` prod yang ada tetap start) dan **satu entri beat baru**. Rancangan:
`docs/ROADMAP.md` #4/#17/#20 dan `docs/ARCHITECTURE.md` bagian 3.7.

**Saat upgrade dari 0.5.0:**
1. Deploy biasa (bangun ulang image api, worker, dan web). Tidak ada migrasi.
2. **Restart `beat`** (deploy yang membuat ulang container sudah cukup): jadwal dibangun sekali saat import, dan entri
   `ioc-enrich-pending` (tiap 15 menit, antrean `maintenance`) baru muncul sesudahnya.
3. **OTX langsung aktif** kalau `OTX__API_KEY` sudah terisi (di prod sudah): sekitar 3.300 IOC bertipe IP, domain, dan hash
   mengantre, dan batas 25 per run (empat run per jam) membuat backfill-nya makan kira-kira satu setengah hari. Jatahnya
   `OTX__RATE` (bawaan `300/hour`).
4. **Opsional**: isi `ABUSEIPDB__API_KEY` (gratis 1000 cek per hari; jatah platform `ABUSEIPDB__RATE=40/hour`). **Jangan
   isi `VIRUSTOTAL__API_KEY` dengan key gratis**: dokumentasi VirusTotal melarang API publiknya untuk produk atau layanan
   komersial. Syarat pemakaian AbuseIPDB dan OTX belum dicek.
5. Default `max_items` scraper `new_cve` naik dari 300 ke 600. Override dari control plane (`scraper_config`) tetap menang atas
   default; kalau pernah diset kecil (mis. 100) saat memadamkan masalah, reset supaya default baru berlaku.

### Ditambah
- **Enrichment reputasi IOC** (#4, #55, #58): task `ioc.enrich_pending` mengisi kartu "TIP Enrichment" di detail IOC (UI-nya
  sudah ada, belum ada yang menulisnya). Provider: **AbuseIPDB** (IP), **VirusTotal** (IP, domain, URL, hash), dan **OTX**
  (IP, domain, hash); hanya lookup (GET), tidak pernah mengirim atau memindai apa pun. Dipilih IOC yang belum punya kartu
  provider itu atau kartunya lebih tua dari TTL (3, 30, dan 7 hari), terbaru dulu; nilai di-refang; IP non-publik tidak
  dikirim; jatah per jam lewat Redis; commit per IOC. Satu IOC gagal tidak menghentikan yang lain; 401/403/429 atau tiga
  kegagalan beruntun menghentikan provider itu di run tersebut; log hanya memuat nama kelas exception dan kode status
  (tanpa pesan, karena bisa memuat potongan kunci). Setting baru: `ABUSEIPDB__API_KEY`/`ABUSEIPDB__RATE`,
  `VIRUSTOTAL__API_KEY`/`VIRUSTOTAL__RATE`, `OTX__RATE`.
- **Tiga panel Dashboard CVE** (#17, #54): **Unresolved backlog by age** (CVE yang belum selesai per severity dan pita umur
  0-7, 8-14, 15-30, 31+ hari, plus jumlah yang melewati 14 hari), **Exploited or likely to be exploited, still
  unresolved** (KEV atau EPSS >= 0,1 yang belum selesai, KEV dulu, 10 teratas dengan jumlah sebenarnya), dan **Most
  affected tech**. Respons `GET /api/cve/dashboard` mendapat `backlog`, `exploit_risk`, `exploit_risk_total`, dan `top_tech`
  (hanya menambah).
- `make check-orphaned-tickets [ARGS='--client acme']` (#52): daftar tiket CVE tanpa baris tracker (sisa `purge-orphaned`
  lama). Hanya membaca dan sengaja tanpa `--apply`; di prod hasilnya 0.
- Dashboard CVE: baris `UNRATED` di tabel "Mean time metrics by severity" (hanya bila ada CVE tanpa severity dan tanpa skor)
  dan kolom Unrated di tabel volume bulanan (#51).

### Diubah
- **`new_cve`** (#50): kandidat diproses bergiliran antar tech (dulu menurut urutan abjad techstack, sehingga tech di
  belakang abjad kelaparan saat cap tercapai); run yang berhenti karena `max_items` kini berstatus **`partial`** dan mencatat
  peringatan `cve_max_items_reached` (dulu `ok` tanpa jejak); default `max_items` 300 menjadi 600. Status `partial` kini
  benar-benar dikeluarkan `Runner` (sebelumnya dikenali DB dan UI tetapi tidak pernah muncul); CLI memperlakukannya sebagai
  run selesai.
- **Ranking newsletter** (#53): judul yang utuh satu nama berkas (tanpa spasi, berakhiran ekstensi dokumen) tidak lagi
  mengambil slot Highlight; artikelnya tetap disarankan di section-nya. Judul di Newsroom tidak berubah.
- Respons `POST /api/cve/cisa-lookup` dan task `cve.enrichment_sweep` memuat `removed_cves` dan `reset_skipped` (hanya menambah).

### Diperbaiki
- **Flag KEV tidak pernah turun** (#52): CVE yang dicabut CISA dari katalog KEV tetap bertanda `cisa_kev` dan
  `active_exploitation` selamanya. `run_cisa_kev_lookup` kini menurunkannya untuk CVE yang dicek, **hanya bila katalog berisi
  minimal 1000 entri** (respons kosong atau terpotong, mis. bentuk JSON yang berubah, tidak boleh menurunkan flag semua CVE;
  dilewati dengan `reset_skipped` dan peringatan `cisa_kev_reset_skipped`). Isian analis di tiket tidak tersentuh.
- **Crossref PIR dan aktor** (#51): CVE yang valid di dua client keluar dua kali dan memakai dua slot dari batas 50/30; kini
  satu baris per CVE (baris terkuat), dedupe dilakukan sebelum batas.

### Diketahui / belum dikerjakan
- **Provider enrichment belum pernah dipanggil ke layanan sungguhan**: pemetaan dan klien dites dengan respons tiruan, dan
  bentuk respons OTX serta atribut VirusTotal dicek ke dokumentasi atau endpoint publiknya. Hasilnya belum memengaruhi
  `confidence_score` atau `actionability_*`. URL belum didukung di OTX; urlscan, GreyNoise, dan Shodan belum ada.
- **Tiga panel Dashboard CVE belum dilihat di browser** (lolos `tsc`, `eslint`, dan build). `OVERDUE_DAYS` (14) dan `EPSS_HIGH`
  (0,1) adalah nilai awal; belum ada target SLA per severity (ROADMAP #16). Grafik stacked bulanan tidak memuat CVE
  unrated.
- Judul Newsroom untuk artikel dari `blackorbird` tetap berupa nama berkas (keputusan membersihkannya di scraper belum diambil).
- `trending_cve` hanya mencari tahun berjalan; mulai terasa awal Januari 2027 (ROADMAP #20).
- `new_cve` masih bergantung pada pencarian kata kunci NVD: di prod 14 run `fetch_error` dalam tiga hari terakhir karena NVD
  503. Akar masalahnya (nama tech dicocokkan sebagai teks) baru hilang setelah cutover #19.

## [0.5.0] - 2026-10-14

Dua fitur prioritas dari masukan tim (ROADMAP #21 dan #22): **Recap mingguan** yang lebih murah dan diperiksa kualitasnya,
dan **Newsletter bulanan** berbahasa Indonesia dengan template baru, logo, dan artikel yang sudah disarankan. Ada **empat
revisi migrasi**, **tanpa kunci `.env` baru** dan **tanpa dependensi baru**. Beberapa perilaku berubah dan bisa memutus
skrip atau klien API (lihat langkah upgrade dan Diubah). Rancangan dan hasil ukur: `docs/ROADMAP.md` #21/#22 dan
`docs/PLAN_RECAP_NEWSLETTER.md`; alur teknis: `docs/ARCHITECTURE.md` bagian 3.5 dan 3.6.

**Saat upgrade dari 0.4.1:**
1. Deploy biasa (bangun ulang image api, worker, dan web). Service `migrate` menjalankan empat revisi berurutan:
   `f6c3a9d2b8e1` (recap: `kind`, `period_start`, `period_end`; kunci unik pindah dari `date` ke `(kind, date)`),
   `a042eff910ac` (cache ringkasan artikel newsletter dan kolom periode), `1dbf6006abaf` (tabel `newsletter_suggestions`),
   `7e51efe6d78b` (kolom `daily_recaps.quality`). Semuanya aditif kecuali pergantian kunci unik di `daily_recaps`;
   downgrade revisi pertama bisa gagal kalau recap mingguan dan harian sudah berbagi tanggal. Backup Postgres dari
   `make deploy` tepat sebelumnya adalah jalan mundurnya.
2. **Restart `beat`** (deploy yang membuat ulang container sudah cukup): jadwal dibangun sekali saat import. Entri recap
   harian hilang; muncul `recap-generate-weekly` (Senin 00:15 UTC = 07:15 WIB) dan `newsletter-prepare-monthly`
   (Senin-Jumat 02:00 UTC = 09:00 WIB, hanya bekerja di hari kerja pertama bulan dan 7 hari sesudahnya).
3. **Backfill recap mingguan** untuk pekan yang sudah berakhir sebelum deploy dan belum punya recap (untuk edisi Oktober:
   pekan Senin 28 Sep, 5, 12, dan 19 Okt; pekan yang berakhir sesudah deploy datang dari jadwal): halaman Recap, pilih **Week**, pilih tanggal di pekan itu, Generate, atau
   `POST /api/recap/generate?kind=weekly&week_start=<Senin>`. **Buat berurutan dari yang paling lama**: perbandingan dan
   scorecard hanya dihitung saat sebuah pekan dibuat dan memakai pekan sebelumnya. Pekan yang dibuat sebelum 0.5.0 tidak
   punya data `quality`; regenerasi dengan `force=true`. Edisi newsletter Oktober (Senin 2 Nov) memakai recap pekan
   28 Sep sampai 1 Nov, jadi recap pekan 26 Okt harus lahir dari jadwal Senin 2 Nov 00:15 UTC (atau dipicu tangan).
4. **Klien API newsletter**: field request `highlight`, `apac`, `global_news`, dan `indonesia` dihapus dari
   `POST /api/newsletter/preview` dan `/draft-email`. Pakai `highlights` (minimal satu) dan `<section>_full` /
   `<section>_compact`. Satu-satunya pemakai field lama yang diketahui adalah halaman Newsletter di web, dan itu sudah diganti.
5. **Build newsletter berbahasa Indonesia yang pertama lebih mahal**: semua cache ringkasan yang ada berbahasa Inggris,
   jadi tiap kartu penuh diringkas ulang (satu fetch dan satu panggilan LLM per kartu; baris compact tidak kena).
6. `LLM__RATE_LIMIT` tidak dipakai siapa pun tetapi **jangan dihapus** dari `.env` prod: fieldnya masih ada di `Settings`
   dan tetap diterima.

### Ditambah
- **Recap mingguan** (#21): recap Senin-Minggu menurut tanggal UTC, dibuat otomatis Senin 07:15 WIB. Prompt dibangun dari
  agregat (artikel satu klaster jadi satu baris, batas per kategori), sehingga satu panggilan LLM menggantikan tujuh.
  Pekan yang Minggunya belum lewat dan tanggal yang bukan Senin ditolak (400); pekan tanpa artikel, tweet, dan CVE tidak
  memanggil LLM. Pemicu tangan satu hari tetap ada (`kind=daily`, default). Hasil ukur di dev: dibanding tujuh recap harian,
  token prompt -71%, total token -72%, waktu -73% (pekan beda, lihat ROADMAP #21).
- **Token usage tercatat** di tiap recap (`token_usage`: token dari gateway, `wall_ms`, `input_chars`, jumlah item per
  seksi prompt) dan halaman Recap menampilkannya.
- **Kualitas recap**: perbandingan dengan pekan sebelumnya (selisih mutlak dan persen, plus "baru pekan ini" untuk threat
  actor, kampanye, dan CVE; dihitung di kode, tanpa LLM), **pemeriksaan grounding** (CVE id, nama actor, tema kampanye, dan
  sumber story harus ada di masukan; yang gagal dibuang dari tampilan dan dicatat di `quality.grounding.dropped`), dan
  **scorecard prakiraan** (panggilan yang sama menilai prakiraan pekan lalu: happened / partly / not_happened / unclear;
  analis bisa meng-override lewat `PATCH /api/recap/{recap_id}/scorecard/{event_id}`; hit rate 8 pekan, `partly` = 0,5,
  `unclear` tidak dihitung). Semuanya tampil di halaman Recap, termasuk tautan ke artikel sumber tiap story.
- **Newsletter bulanan** (#22): jadwal `newsletter.prepare_monthly` menyiapkan saran edisi bulan sebelumnya di hari kerja
  pertama (Senin-Jumat, tanpa daftar libur), dengan kejar sampai 7 hari kalau worker sempat mati. Tidak ada yang dikirim
  otomatis; hasilnya menunggu di tabel `newsletter_suggestions`.
- **Saran artikel dengan alasan**: ranking dari data tersimpan (KEV, PoC, insiden terkonfirmasi, tech terpantau, negara
  client, Indonesia/APAC, liputan, sumber, confidence) menempatkan artikel ke Highlights, Asia Pacific, Global, dan
  Indonesia dalam tiga tier (kartu highlight, kartu penuh, baris compact "Also Noted"). `GET /api/newsletter/suggestion`
  dan `POST /api/newsletter/suggestion/rebuild`. Set negara APAC baru ada di `cti_core/regions.py`.
- **Executive Summary** berbahasa Indonesia: satu panggilan LLM merangkum recap mingguan yang menyentuh bulan itu, dengan
  pemeriksaan grounding yang sama (CVE karangan diganti `[CVE tidak terverifikasi]`). Kalau panggilan gagal, ranking tetap
  tersimpan, ringkasan kosong, dan `summary_meta.error` hanya memuat nama exception dan kode HTTP (tanpa pesan, karena bisa
  memuat potongan kunci); hari kerja berikutnya mengulang hanya langkah ringkasan.
- **Composer newsletter** terbuka sudah terisi saran (banner Use suggestion / Merge bila antrean sudah ada, tombol Build
  suggestion bila belum ada saran), bisa dinaik-turunkan tier-nya, ditukar, dan dibuang; Executive Summary bisa disunting
  dengan peringatan untuk ekor bulan yang belum tercakup; peringatan ukuran email sebelum draft; badge untuk kartu yang
  diringkas dari metadata dengan tombol Re-summarise; pilihan bahasa `id`/`en`.
- **Template email baru** (layout tabel dengan CSS inline, tanpa flex, kontainer 640 px, fallback Outlook desktop; **tanpa mode
  gelap**: Outlook membalik warna email sendiri dan mengabaikan `color-scheme`, jadi palet terang dikunci dengan aturan
  `[data-ogsc]` / `[data-ogsb]`, sedangkan app Gmail membalik sendiri dan tidak bisa dikunci) dengan
  **logo perusahaan inline** (lampiran `cid:` pada draft Graph, tanpa panel putih) dan **ringkasan artikel berbahasa
  Indonesia** (glosarium istilah `newsletter_glossary.py`; heading tetap Inggris termasuk "Campaigns").
- **Cache ringkasan artikel** (`newsletter_article_summaries`, kunci `(article_id, language)`): preview dan draft tidak lagi
  mengulang fetch Playwright dan panggilan LLM.
- **Scraper baru**: AWS Security Blog (`aws_security`), Red Hat Security, Cloud Vulnerability Database, dan Zeroday
  Initiative.

### Diubah
- **Daftar CVE di prompt recap**: satu baris per `cve_id` (dulu CVE yang sama dihitung per client), diurutkan KEV, PoC, CVSS
  menurun (dulu urutannya sembarang), baris false-positive dibuang lebih dulu.
- **Recap harian tidak lagi dijadwalkan**; entri beat dan task `recap.generate_daily` dihapus. Halaman Recap membuka recap
  mingguan terbaru dan punya toggle Day/Week.
- **Newsletter**: subject memakai periode (`[CTI Newsletter] Threat Intelligence Digest — October 2026`; baris riwayat lama
  tetap "Week N, YYYY"); `preview` tidak lagi menyimpan baris riwayat dan tidak menulis IOC atau mention CVE; draft yang
  gagal di Graph tidak meninggalkan baris; satu pengiriman = satu baris. `newsletter_id` di respons preview selalu `null`.
- **Batas isi newsletter**: Highlights maksimal 3, kartu penuh maksimal 4 dan baris compact maksimal 15 per section (dulu
  satu highlight dan maksimal 5 kartu per section). Field request lama dihapus (langkah upgrade 4).
- Dialog preview newsletter selebar email (dulu terkunci 24 rem di desktop); jumlah per section di riwayat menjumlah kartu
  dan baris compact.

### Diketahui / belum dikerjakan
- **Draft Graph asli sudah dilihat hanya di new Outlook**: mode terang rapi (logo inline, header, Executive Summary
  Indonesia), mode gelap dikunci ke palet terang tetapi belum dicek ulang di draft baru. Outlook desktop (klasik), Outlook
  web, dan Gmail belum dilihat; tangkapan layar menutup ROADMAP #22.
- **Set negara APAC** (`cti_core/regions.py`: Bank Dunia East Asia & Pacific dan South Asia) adalah keputusan baru dan
  belum dikonfirmasi tim; bobot ranking adalah nilai awal yang disetel setelah edisi pertama.
- Ringkasan bulanan tidak mencakup ekor bulan yang pekannya belum selesai pada hari kerja pertama (bulan yang berakhir di
  tengah pekan; edisi Oktober tidak terkena). Ekor itu tercatat di `summary_meta.uncovered` dan tetap ada di artikel
  ter-ranking.
- State composer newsletter tidak disimpan: reload mengisi ulang dari saran dan menghapus suntingan.
- Saat tidak ada klaster kampanye di data, model tetap mengarang tema `active_campaigns` dan nama actor; pemeriksaan
  grounding membuangnya (`quality.grounding.dropped`, terlihat di dev) sehingga tidak tampil, tetapi promptnya belum
  dirapikan untuk kasus itu. `article_id` terisi untuk semua top story di dev.
- Judul artikel yang berupa nama file (mis. `2026-09-28-AgtaBackup-RAT-Campaign.txt`) bisa menjadi highlight di saran;
  ranking belum menyaringnya, analis menulis ulang judulnya.

## [0.4.1] - 2026-10-09

Perbaikan kecil hasil pemeriksaan 0.4.0 di server dev: teks versi terdampak (`affected`) yang diawali `<=` dua kali, dua
keterangan di UI yang tidak sesuai isinya, dan satu perbaikan runbook. **Tanpa migrasi, tanpa kunci `.env` baru, tanpa
perubahan dependensi, tanpa perubahan kontrak API.**

**Saat upgrade dari 0.4.0:**
1. Deploy biasa (bangun ulang image api, worker, dan web). Tidak ada revisi migrasi baru.
2. **Perbaiki teks `affected` yang sudah tersimpan, SESUDAH deploy** (kode 0.4.0 menulis ulang teks rusak untuk CVE 8 hari
   terakhir di tiap run `new_cve`, jadi menjalankannya sebelum deploy percuma). Cek jumlahnya dulu:
   `SELECT count(*) FROM cve_affected WHERE affected ~ '^.*?: <= [<>=!]';`. Lalu jalankan skrip (idempoten, satu transaksi
   yang batal sendiri bila jumlah baris tidak cocok; cadangannya backup Postgres dari `make deploy` tepat sebelumnya):
   `docker compose --env-file docker/stack.env --profile app exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -X -q' < tools/ops/fix_affected_double_operator.sql`.
   Di dev terukur 46 baris `cve_affected` dan 14.378 record mirror `cve_records` (12% dari 117.898) yang rusak.
   **Wajib sebelum cutover `CVE_MIRROR__PROMOTE=live`**: promosi menyalin `affected_lines` apa adanya ke tracker.

### Diperbaiki
- **Teks versi terdampak diawali `<=` dua kali** (mis. `mariadb-connector-nodejs: <= >= 3.3.0, < 3.5.4`): CNA seperti GitHub
  menulis rentang versinya sendiri di `versions[].version`, dan parser meng-awali semuanya dengan `<=`. Teks itu tampil di
  tab Details dan CVE DB serta mengisi Affected Version di form Ticket. Sekarang hanya versi polos (`1.12.0`, `22.7R2.4`) yang
  diberi `<=`; teks bebas dipakai apa adanya dan `version` kosong dilewati. `lessThan` dan `lessThanOrEqual` tidak berubah.
  Berlaku untuk `new_cve` dan sinkronisasi mirror. Baris yang sudah tersimpan: langkah upgrade 2.
- **Exec: keterangan kartu "Critical CVEs"** tertulis "cisa_kev flagged", padahal angkanya jumlah CVE berseverity critical
  (di dev 12, yang KEV hanya 1). Keterangannya kini "by CVSS severity"; angkanya tidak berubah.
- **Dashboard CVE: tile "CVEs detected"** tidak menyebut CVE tanpa skor CVSS, sehingga rinciannya (89) tidak menjumlah ke total
  (101). Kini ditutup ` · N unrated` bila ada.
- **Runbook cutover** (`docs/CVE_CATALOG_CUTOVER.md`): perintah pantau `cve_mirror_synced` dipindah ke blok kode sendiri
  (disalin utuh ke shell, `ok|noop` terbaca sebagai pipe), dan Tahap 3 memuat langkah membersihkan teks `affected` di mirror.

### Diketahui / belum dikerjakan
- Batas bawah rentang `lessThan` tidak ikut ditulis (`version: "3.3.0", lessThan: "3.5.4"` menjadi `< 3.5.4`, jadi rentang
  tertutup terbaca seperti "semua versi sebelum 3.5.4"). Menambahkannya mengubah hampir semua teks `affected` tersimpan
  (193 dari 333 di dev), jadi dipisahkan sebagai keputusan sendiri.
- KPI "Critical CVEs" dan tabel CVE exposure di Exec menghitung tracker **semua client** (tanpa filter `client_id`) dan hanya
  10 tech teratas (diurut jumlah critical). Apakah angkanya harus per client, atau berbasis KEV, menunggu keputusan produk.
- Tabel "Mean time metrics by severity" dan "Monthly CVE volume by severity" di Dashboard CVE belum menyebut CVE unrated
  (API belum mengirim bucket-nya).
- Butir "Diketahui" 0.4.0 lainnya masih berlaku.

## [0.4.0] - 2026-10-09

Perbaikan logic CVE Tracker hasil analisa end to end (scraper, repo, API, UI), ditambah info "diupdate per kapan" dan
tombol cek manual CVE baru di tab CVEs. **Tanpa migrasi, tanpa kunci `.env` baru, tanpa perubahan dependensi.**
Beberapa perilaku API berubah dan bisa memutus skrip (lihat langkah upgrade dan Diubah). Alur lengkap CVE Tracker:
`docs/CVE_TRACKER_FLOW.md` (ikut diperbarui).

**Saat upgrade dari 0.3.0:**
1. Tidak ada langkah khusus selain deploy biasa (bangun ulang image api, worker, dan web). Tidak ada revisi migrasi baru.
2. **Skrip dan klien API yang memanggil CVE Tracker** perlu dicek terhadap perubahan di bawah: FP, ticket, dan ack atas
   CVE yang tidak ada di tracker client kini `404`; ID CVE yang formatnya salah `422`; `analyst_name` di body
   acknowledge diabaikan (nama = user yang login); `purge-orphaned` hanya admin/superadmin.
3. **Export Excel CVE Tracker dari UI** memfilter tanggal menurut pilihan **Date by** (default *Published*). Laporan
   bulanan berbasis tanggal deteksi harus memilih *Detected* (sebelumnya export dari UI selalu memakai tanggal deteksi).
4. Digest `recap`, tabel CVE exposure di Exec, `crossref`, dan daftar CVE untuk monitor PoC GitHub kini menilai false
   positive **per client**, jadi CVE yang dulu hilang karena satu client menandainya FP bisa muncul lagi (lihat Diubah).

### Ditambah
- **Info "diupdate per kapan" dan tombol cek manual CVE baru** di tab CVEs: baris di bawah filter menampilkan kapan sumber
  terakhir dicek dengan sukses (WIB), CVE terbaru yang terdeteksi, dan kapan cek otomatis berikutnya; percobaan terakhir
  yang gagal (mis. `rate_limited`) dilaporkan terpisah supaya data tidak tampak baru. Tombol **Check for new CVEs**
  (admin saja) mengirim tugas yang sama dengan jadwal ke jalur yang aktif, yaitu scraper `new_cve` (default) atau mirror
  CVE List V5 bila promosi `live`; UI menunggu hasilnya sendiri dan melaporkan "N new CVEs" (menyerah setelah 15 menit).
  API: `GET /api/cve/freshness` dan `POST /api/cve/check-new` (audit `check_new_cves`; `409` kalau run masih berjalan
  atau scraper dimatikan, `429` + `Retry-After` selama cooldown 120 detik, `503` kalau broker mati). Cek `new_cve`
  memproses **semua client** sekaligus; yang per client hanya hitungan "CVE baru". Ini bukan "Populate now"
  (`docs/ROADMAP.md` #3).
- **Pilihan "Date by"** (`published` | `detected`, parameter `date_basis`) di `GET /api/cve`, `/stats`, dan `/export`;
  "detected" = hari kalender WIB. UI memakainya sama untuk list, stats, dan Export Excel. Default API tidak berubah
  (list/stats `published`, export `detected`).
- **Ticketing**: `GET /api/cve/tickets?include_fp=` (default `false`) + field `false_positive`, checkbox **Show FP**, dan
  badge FP.
- **`unrated` di `GET /api/cve/stats`** (CVE tanpa skor CVSS: 0 atau NULL) dan kartu **Unrated**, supaya
  critical + high + medium + low + unrated = total.
- **`POST /api/cve/purge-orphaned` melaporkan `protected` dan `protected_cve_ids`** (baris yang dilewati karena punya ticket).
- **`POST /api/cve/draft-email` menerima header `X-Client-ID`** (lihat Diubah).

### Diubah
- **False positive dinilai per baris client `(cve_id, client_id)` di semua tempat yang tidak ber-scope satu client**: lookup
  KEV/EPSS/Exploit-DB (dulu hanya FP client `default` yang dihitung, port perilaku legacy), korelasi CVE di newsletter,
  digest `recap`, tabel CVE exposure di `exec_dashboard`, `crossref` (CVE, PIR, TA), dan daftar CVE monitor PoC GitHub.
  CVE hilang dari digest itu hanya bila **semua** barisnya di-FP oleh pemiliknya masing-masing, dan FP dari client yang
  tidak men-track CVE-nya tidak berlaku untuk client lain. Efeknya: CVE dan hitungan yang dulu tersembunyi karena satu
  client menandai FP kini tampil, dan monitor PoC melakukan beberapa pencarian GitHub tambahan.
- **`acknowledged_by` selalu username yang login.** `analyst_name` dihapus dari body `POST /{cve_id}/acknowledge` (tanpa body)
  dan `bulk-acknowledge` (hanya `cve_ids`); klien lama yang masih mengirimnya diterima, field-nya diabaikan. Audit tidak
  lagi memuat nama kedua. Data lama tidak dimigrasi.
- **Ack pertama menang**: ack tunggal tidak lagi menimpa ack yang sudah ada (nama, `acknowledge_time`, nomor ticket);
  ack ulang tetap `200` tanpa efek, dan dua ack bersamaan berurutan. Dulu ack ulang menggeser `acknowledge_time` (dasar MTTA).
- **FP, ticket, dan ack hanya untuk CVE yang ada di tracker client pemanggil** (`POST /{cve_id}/false-positive`,
  `bulk-false-positive`, `PUT /{cve_id}/ticket`, `POST /{cve_id}/acknowledge`, `bulk-acknowledge`): selain itu `404`
  (`CVE not tracked by this client: ...`; bulk semua-atau-tidak-sama-sekali). Pengecualian: CVE yang sudah punya ticket
  (mis. yatim sesudah purge) tetap boleh diubah. `DELETE /{cve_id}/false-positive` dan `GET /{cve_id}/ticket` tidak diperiksa.
- **`purge-orphaned`**: hanya admin/superadmin (termasuk dry run; sebelumnya analis biasa bisa mengeksekusi penghapusan
  permanen), dan **tidak pernah menghapus baris tracker yang punya ticket atau ack** (definisi sama dengan
  `reconcile_cve_tech`); penanda FP baris yang dilindungi dibiarkan. Eksekusi tanpa yang bisa dihapus dilaporkan
  `dry_run: false`, `deleted: 0` (dulu `dry_run: true`).
- **List, stats, dan Export Excel dari UI memakai satu pilihan "Date by"** (default Published); lihat langkah upgrade 3.
- **Ticketing menyembunyikan CVE FP secara default** (mengikuti tab CVEs, dashboard, dan export); aturan UI "Acknowledge
  dulu sebelum Mark FP" tidak berubah.
- **Nomor ticket**: bulan dibaca dalam WIB (dulu UTC) dan penomoran diserialkan dengan `pg_advisory_xact_lock`. Tracking ID
  di draft email memakai nomor ticket yang sudah ada (multi-CVE: dipisah koma), bukan nomor "intipan" yang tidak pernah
  disimpan. Tab Ticket melabeli nomor sebelum disimpan sebagai pratinjau.
- **`draft-email` dan `GET /api/cve/prioritize` ber-scope client pemanggil** (baris client lain tidak lagi memberi CVE dobel,
  `product_name`, atau `in_tech_stack`). CVE yang belum di-track client pemanggil di `/prioritize` tetap jatuh ke baris client lain.
- **ID CVE divalidasi dan dinormalisasi** di path dan body FP, ticket, acknowledge, exploit-lookup, dan draft-email: huruf
  besar, spasi pinggir dibuang, format `CVE-YYYY-NNNN` (4-11 digit ASCII); selain itu `422` dan tidak ada yang ditulis
  (satu id salah menggagalkan seluruh daftar bulk). Id kembar di bulk dihitung sekali.
- **Dropdown Tech di tab CVEs** (`GET /api/cve/tech-list`) hanya menawarkan tech yang bisa tampil di tab (entri aktif);
  baris yatim dan entri nonaktif tidak lagi ditawarkan. Client tanpa entri techstack tetap tanpa filter.

### Diperbaiki
- **`new_cve` melabeli jam UTC dengan `+07:00`**: `pubEndDate` mundur 7 jam, CVE baru telat tercatat dan MTTD membengkak.
  Sekarang offset `+00:00`.
- **Mention artikel memakai substring**: `CVE-2026-1234` cocok ke `CVE-2026-12345`. Sekarang batas angka.
- **Nomor ticket bisa kembar**: dua request bersamaan membaca nomor maksimum yang sama dan yang kedua gagal
  `IntegrityError` (500); ack pertama atas ticket yang sama-sama belum ada juga bisa bertabrakan.
- **`bulk-acknowledge` dan `bulk-false-positive` dengan id kembar** kena `IntegrityError`.
- **`/stats`: jumlah bucket tidak sama dengan `total`** untuk CVE tanpa skor CVSS (kini bucket `unrated`).
- **Korelasi CVE di newsletter** (`cve_mentions`, `possibly_exploited_wild`) memakai FP client `default` saja; kini
  true positive per baris client, sama dengan lookup KEV/EPSS/Exploit-DB.
- **Dashboard: console React "two children with the same key"**: peta negara memberi key `"undefined"` untuk N. Cyprus,
  Somaliland, dan Kosovo (tanpa id numerik di `world-atlas`).
- **Form Ticket**: Acknowledge me-remount form sehingga isian yang belum disimpan hilang; ticket kosong yang baru dibuat
  menghapus prefill Affected Asset/Version; Save/Acknowledge tidak me-refresh Ticketing, dashboard, dan list CVE;
  Ticketing salah menampilkan "CVE sudah di-purge" untuk CVE yang techstack-nya dihapus; tautan "NVD" bisa mengarah
  ke Tenable (label kini mengikuti host).

### Diketahui / belum dikerjakan
- Lookup KEV, EPSS, dan Exploit-DB masih terbuka untuk semua analis (`require_auth`); Exploit-DB bulk berat dan bisa
  dipicu analis mana pun.
- "Severity" punya tiga versi di UI (mentah, "effective" yang naik satu tingkat bila ada PoC, dan `adjusted_risk_score`);
  `cisa_kev_detail` (termasuk `due_date`) tersimpan tapi tidak ditampilkan.
- Flag `cisa_kev`/`active_exploitation` tidak pernah dikembalikan ke `false` kalau CISA menghapus entri dari katalog KEV.
- `trending_cve` hanya mencari `CVE-<tahun berjalan>-`; CVE tahun lalu yang sedang ramai tidak tertangkap (menambahkannya
  menambah biaya tweet di X API dan sintaks query perlu divalidasi ke API asli).
- Tidak ada kode yang menulis `cve_threat_actors` dan `cve_ttps`, jadi cabang TA/TTP di `crossref` tanpa data.
- `recap` dan `crossref` mengembalikan satu baris per client: CVE yang di-track dua client muncul dua kali.
- Status "Resolved" tanpa `actual_remediation_date` tidak masuk MTTR (terlihat dari `n` di dashboard); validasi isian ticket:
  `docs/ROADMAP.md` #18.
- Ticket yatim dari `purge-orphaned` versi lama tidak dibersihkan otomatis (cek: ticket tanpa baris tracker).
- `cve_newsletter_mentions` hanya ditulis ke satu baris tracker (client mana pun) dan belum dibaca siapa pun.

## [0.3.0] - 2026-10-08

Katalog tech + mirror CVE (`docs/ROADMAP.md` #19), notifikasi Telegram CVE baru, satu pencocok nama tech
bersama, dan Chromium di CI. Fitur katalog/mirror/cutover **mati secara default**: tanpa flag `CVE_MIRROR__*`
perilaku pipeline CVE sama seperti 0.2.1. Ada 4 migrasi baru dan satu topik Telegram baru, `cve_new` (lihat di bawah).

**Saat upgrade dari 0.2.1:**
1. Jalankan migrasi (`up -d` sudah menjalankan service `migrate`): revisi baru `e8c2a4b6d1f3` (kolom
   nullable `cve_tracker.published_at`, aman untuk data lama), `b7e3d9a1c5f2` (tabel katalog/mirror/target +
   `techstack_entries.active`, semua entri tetap aktif) dan `d4a9c7e1b3f6` (`cvss_vector` jadi TEXT, hanya
   mengubah metadata) dan `e5b2d8f4a7c1` (tabel `cve_promotion_shadow`, kosong). Kontrak API hanya bertambah:
   `GET /api/cve/dashboard`.
2. Jalankan sekali `make backfill-published-at` (laporan dulu, lalu `ARGS='--apply'`;
   `docs/SCRAPER_MAINTENANCE.md` 4.H) supaya CVE lama punya jam di kolom "CVE Reported Date" export --
   tanpa itu mereka tampil tanggal saja.
3. **Tambahkan topik `cve_new` ke `TELEGRAM__THREAD_IDS` di `.env` host** (`"cve_new": <thread id>`; `0` = chat
   utama tanpa thread). `.env.example` dan `.env.prod.template` sudah memuatnya. Tanpa ini aplikasi tetap
   jalan, hanya ringkasan CVE baru yang tidak terkirim.
4. **Export Excel CVE Tracker: kolom bergeser satu ke kanan** mulai kolom E (lihat Diubah). Makro atau
   skrip yang membaca file export per posisi kolom harus disesuaikan.

### Ditambah
- **Cutover katalog tech** (`docs/ROADMAP.md` #19, irisan 7): saat `CVE_MIRROR__PROMOTE=live` scraper `new_cve`
  ditangguhkan (tidak dijadwalkan beat, `Runner` menolak, health `disabled`, tampil nonaktif); tracker diisi
  pipeline mirror + ringkasan Telegram. Env baru opsional `CVE_MIRROR__KEEP_LEGACY_NEW_CVE` (default `false`;
  `true` = jalan berdampingan). Rollback = `PROMOTE=off` + restart, tanpa migrasi. `tools/ops/catalog_mapping.py`
  (`make catalog-mapping`): ekspor/impor pemetaan techstack->katalog lewat kunci stabil, plus `suggest`.
  `promote_cve_mirror --since`. Runbook langkah demi langkah: `docs/CVE_CATALOG_CUTOVER.md`.
- **UI katalog tech** (`docs/ROADMAP.md` #19, irisan 6; tanpa perubahan backend): halaman CVE Tracker, sub-view
  "Tech Stack" diganti **Monitored Tech** (daftar entri + target, Pause/Resume, tanda "Unmapped" untuk entri lama
  dan tombol **Map to catalog** untuk memetakannya ke katalog; target banyak per entri), **All Tech** (vendor ->
  produk, search-first, produk ber-1 CVE disembunyikan kecuali dicari / "Show all", tombol Monitor) dan **CVE DB**
  (penjelajah mirror CVE dengan aksi Monitor per produk).
- **API katalog, CVE DB, dan Monitor berbasis katalog** (`docs/ROADMAP.md` #19, irisan 5; kontrak hanya
  bertambah): `GET /api/catalog/vendors`, `/vendors/{id}/families`, `/families?q=` (jelajah menyembunyikan
  keluarga ber-1 CVE; `q`/`show_all`/yang sudah di-Monitor selalu tampil; pagination maks 100),
  `GET /api/cve-db` dan `/{cve_id}` (baca-saja atas mirror, tiap produk membawa status Monitor),
  `POST /api/techstack` menerima `vendor_id`/`family_id` (entri katalog; `name` saja = custom seperti dulu),
  `POST/DELETE /api/techstack/{id}/targets` (target terakhir tidak bisa dilepas), `PATCH /api/techstack/{id}`
  `{active}`, `GET /api/techstack?active=`; `TechStackOut` + `active`/`kind`/`targets`. Tugas
  `cve.promote_entry` mengisi riwayat entri yang baru di-Monitor dari mirror (hanya bila
  `CVE_MIRROR__ENABLED` dan `CVE_MIRROR__PROMOTE` menyala). Tanpa migrasi baru.
- **Promosi mirror -> `cve_tracker` dengan mode bayangan** (`docs/ROADMAP.md` #19, irisan 4):
  `cti_core.cve_promotion` mencocokkan tiap CVE mirror ke entri techstack aktif per client (target keluarga >
  target vendor > gate teks lama untuk entri tanpa target; satu baris per (CVE, client)). Flag
  `CVE_MIRROR__PROMOTE=off|shadow|live` (default `off`, hanya berlaku bila `CVE_MIRROR__ENABLED=true`):
  `shadow` menulis tabel baru `cve_promotion_shadow` (revisi `e5b2d8f4a7c1`) tanpa menyentuh `cve_tracker`;
  `live` menulis `cve_tracker` (+ ringkasan Telegram CVE baru yang sudah ada). Tool `make promote-cve-mirror`
  (seluruh mirror, laporan dulu) dan `make compare-promotion-shadow` (bayangan vs `new_cve`, dengan sebab
  selisih). Gate teks `relevant_techs` pindah ke `cti_core.tech_match` (perilaku `new_cve` tidak berubah).
  Entri techstack nonaktif (`active=false`) tidak lagi ikut `reference_data` (semua entri sekarang aktif,
  jadi tidak ada perubahan perilaku). `new_cve` tetap jalan; mematikannya = irisan 7.
  Tool perbandingan membedakan "mirror basi" (CVE terbit pada/setelah record mirror terbaru) dari "tidak ada di mirror".
- **Ingest mirror CVE dari CVE List V5** (`docs/ROADMAP.md` #19, irisan 3): tugas `cve.mirror_sync` (tiap 5 menit,
  kursor + catch-up lewat `deltaLog.json` + antrean percobaan ulang di `job_state`) dan `cve.mirror_purge`
  (retensi tahun kalender, harian 03:30 UTC), skrip isi awal `tools/ops/backfill_cve_mirror.py`
  (`make backfill-cve-mirror SOURCE=... [ARGS=--apply]`, default laporan saja). **Mati secara default**:
  `CVE_MIRROR__ENABLED=false` di `.env.example` dan `.env.prod.template` (key opsional, aman bila belum
  ada di `.env` host); mirror belum dipakai apa pun yang terlihat user (promosi ke `cve_tracker` = irisan 4).
  Default tahun ID yang dipindai skrip backfill = `default_years` (2024-2026 di 2026), bukan hanya tahun
  berjalan dan lalu: CVE berID 2024 yang terbit 2025+ (mis. CVE-2024-11741) harus ikut, retensi memakai
  tanggal terbit.
  Skrip backfill mencetak progress + ETA ke stderr tiap 2000 berkas (laju ukur lokal ~110 berkas/dtk,
  jadi ~17 menit untuk 117 ribu CVE; tanpa progress ia diam sampai selesai).
  Skrip backfill berhenti dengan kode 4 dan menampilkan isi sumber (folder, tahun yang ada) bila tidak ada
  satu pun berkas CVE terbaca, bukan melapor "0" dengan sukses.
  Parser record dipisah jadi `cti_core.cve_record.parse_cve_record`; `new_cve` memakainya tanpa
  perubahan perilaku.
- **Skema katalog tech, mirror CVE, dan target Monitor** (`docs/ROADMAP.md` #19, irisan 2; revisi `b7e3d9a1c5f2`):
  tabel `catalog_vendors`/`catalog_families`/`catalog_family_aliases` (permanen, statistik hanya naik),
  `cve_records`/`cve_record_products` (mirror, dibuang retensi tahun kalender), `techstack_targets`
  (vendor ATAU keluarga per entri) dan kolom `techstack_entries.active` (default true). Repositori
  `cti_core.db.repositories.catalog`. **Belum dipakai aplikasi**: semua entri techstack tetap aktif tanpa
  target dan dicocokkan lewat teks seperti sebelumnya; migrasi aman untuk data lama.
- **`cti_core.catalog_resolve`** (`docs/ROADMAP.md` #19, irisan 1): resolver murni (vendor, produk) mentah dari data
  CNA -> (vendor, keluarga) katalog: normalisasi sadar-unicode, produk sampah tanpa identitas, kunci vendor
  kompak tanpa akhiran legal, lipat versi/edisi jadi keluarga, CPE diutamakan, alias manual. **Belum dipakai
  aplikasi** (tanpa migrasi, tanpa perubahan perilaku); rancangan: `docs/CVE_CATALOG_DESIGN.md`.
- **`tools/ops/spike_cve_catalog.py`**: spike pengukuran katalog tech dari CVE List V5 (`docs/ROADMAP.md` #19, `docs/CVE_TECH_MATCHING.md` 7.1.2). Hanya baca, stdlib saja, jalan di luar image; melaporkan ukuran/kebersihan katalog, keluarga produk, duplikasi ejaan, vonis per tech, dan recall terhadap `cve_tracker` (lewat CSV). Tidak ada migrasi dan tidak mengubah perilaku aplikasi.
- **Ringkasan Telegram CVE baru untuk tech yang di-monitor.** Sebelumnya tidak ada notifikasi otomatis saat CVE
  masuk `cve_tracker`. Sekarang tiap baris tracker yang **baru dibuat** (bukan update) dikumpulkan sepanjang run
  `new_cve` dan dikirim **sekali di akhir run, satu pesan per client**, ke topik Telegram baru `cve_new`:
  maksimal 10 CVE (severity terparah dulu) + "dan N lainnya", selalu < 4096 karakter. Hanya CVE yang terbit
  <= 3 hari (tech baru/backfill tidak membanjiri channel), bukan false positive client itu. Kegagalan kirim tidak
  menggagalkan run (dicatat `cve_new_alert_failed`). Kode: `cti_scraper.cve_alert`, hook `sinks.finish_run`
  dipanggil `Runner`; `CveTrackerRepo.upsert_with_status` mengembalikan penanda baru/update.
- **`cti_core.tech_match`** (`docs/ROADMAP.md` #19): satu definisi "teks ini menyebut tech itu" (kata utuh,
  angka versi menempel diterima, huruf menempel ditolak, istilah < 2 karakter tak pernah cocok), dipakai
  gate dan filter Tenable `new_cve`, `score.py`, `cve_priority`, dan `reconcile_cve_tech`. Tidak ada
  migrasi dan tidak ada kolom baru (kolom `aliases` yang sempat direncanakan dibuang).
- **`docs/CVE_TECH_MATCHING.md`**: catatan satu topik soal kolom Tech di CVE Tracker (masalah, akar masalah,
  solusi 0.2.1, cara memverifikasi, batasan, dan rencana standarisasi techstack). Rencananya dicatat di
  `docs/ROADMAP.md` #19; belum dikerjakan.
- **Dashboard CVE Tracker** (sub-view "Dashboard" di `/cve`, endpoint `GET /api/cve/dashboard?year=`):
  pengganti sheet Dashboard di workbook Excel `CVE_Tracker_Dashboard.xlsx`. Isinya KPI, MTTD/MTTA/MTTR
  per severity dan per owner team, tren bulanan per severity (chart + tabel), posisi CVE per tahap, dan
  10 CVE paling lambat. Scope sama dengan tab CVEs (client aktif, techstack aktif, tanpa false positive).
  Tidak butuh migrasi, dan data Excel tidak diimpor. Definisi metrik ada di
  `cti_api.services.cve_dashboard`; beda dari rumus Excel yang disengaja: nol ikut dihitung (plus median,
  p90, dan jumlah data), resolution rate dibagi CVE yang memang butuh tindakan (bukan semua baris), MTTD
  dalam hari (`detected_on` - `published`; di Excel selalu 1 atau 6 jam), MTTR tidak dihitung untuk
  "Not Affected", dan tidak ada batas baris.
- **Jam publish MITRE disimpan** di `cve_tracker.published_at`. `new_cve` dulu memotong
  `cveMetadata.datePublished` jadi tanggal (`published`, tetap ada); sekarang jam lengkapnya ikut
  tersimpan (UTC). Scraper tidak menimpa nilai yang sudah ada dengan kosong.
- **`tools/ops/backfill_cve_published_at.py`**: mengisi `published_at` untuk CVE lama dengan mengambil ulang
  record MITRE. Default laporan saja; `--apply` baru menulis; `--client` membatasi cakupan. Hanya mengisi
  yang kosong, dan tidak menulis kalau tanggal MITRE beda dengan `published` yang tersimpan (dilaporkan
  `MISMATCH`). Dijalankan lewat `make backfill-published-at [ARGS='--apply --client <id>']` (container
  `worker` yang sudah ada, `tools/` di-mount read-only). Playbook: `docs/SCRAPER_MAINTENANCE.md` 4.H.
- **CD otomatis ke produksi**: `.github/workflows/deploy.yml` men-deploy tiap push ke `main` yang lolos
  CI, lewat runner self-hosted di host produksi (host privat, tanpa port masuk). `tools/ops/deploy.sh`
  (juga `make deploy`) melakukan backup Postgres, menandai image berjalan sebagai `:prev`, build,
  `up -d` (migrasi dulu), menunggu sehat, dan rollback otomatis + alarm Telegram bila gagal (tanpa
  `--yes`: downgrade DB tidak pernah otomatis). Setup dan batasan: `docs/CI_CD.md`.

### Diubah
- **Entri techstack nonaktif (`active=false`) = disembunyikan, tidak dihapus** (irisan 5): tidak tampil di tab
  CVEs, `/stats`, dashboard, export, dan `tech-list`; tidak ikut `reference_data`/`score.py`; `purge-orphaned`
  tidak menghapus barisnya; ticket tetap. Client yang punya entri tapi semuanya nonaktif melihat tab kosong
  (bukan "tanpa filter"); client tanpa entri sama sekali tetap tanpa filter. **`GET /api/cve/export` kini
  mengikuti scope tab (entri aktif)**: sebelumnya tidak menyaring techstack, jadi baris yatim ikut export
  dan sekarang tidak.
- **Pencocok tech di `score.py` dan `cve_priority` kini kata utuh (sebelumnya substring).**
  Alert topik `tech_stack` (judul artikel/tweet dan vendor CVE) dan flag `in_tech_stack` di skor prioritas
  CVE tidak lagi cocok ke kata yang hanya mengandung nama tech (`go` ~ `google`, `edge` ~ `knowledge`), dan
  nama tech bertanda baca (`node.js`, `c++`) tidak lagi diperlakukan sebagai regex. Efeknya terlihat sebagai
  alert/bobot prioritas yang berkurang untuk pasangan yang dulu cocok kebetulan. `reconcile_cve_tech`
  memakai pencocok yang sama dengan scraper: **bangun ulang image worker sebelum menjalankannya**.
- **Export Excel CVE Tracker (`GET /api/cve/export`)**: kolom baru **Reported by System** tepat di
  sebelah kanan **CVE Reported Date**. Isinya `detected_on`, kapan scraper pertama dapat CVE-nya.
  "CVE Reported Date" sekarang `HH:MM DD-MM-YYYY` (WIB, mis. `20:53 31-08-2026`) dan berisi jam publish
  asli dari MITRE (`published_at`); CVE yang belum punya jamnya tampil tanggal saja (`DD-MM-YYYY`), bukan
  jam tebakan. Sebelumnya kolom "CVE Reported Date" sendiri memakai `detected_on`, jadi dua kolom itu tidak
  bisa dibedakan. Kolom sesudahnya bergeser satu ke kanan (Severity jadi F, Closure Date jadi V).
  Template `CVE_Tracker_template.xlsx` ikut diubah: header tabel, lebar kolom, dan kotak form kanan atas
  (R1:V4) digeser; dropdown sisa di V3/V4 (daftar "On Track, At Risk, ...", tidak dipakai apa pun) dibuang.
  Kolom "Date Acknowledged by CTI Team" tidak berubah (`YYYY-MM-DD HH:MM:SS`).

### Diperbaiki
- **`cve_tracker.cvss_vector` dan `cve_records.cvss_vector` terlalu sempit (`VARCHAR(100)`)**: vektor CVSS dengan
  metrik temporal/environmental mencapai 117-125 karakter (CVE-2025-1787, CVE-2025-27363) dan gagal
  `StringDataRightTruncation`. Ketemu di backfill mirror pada data nyata; `new_cve` punya kerentanan yang sama
  terhadap CVE seperti itu. Revisi `d4a9c7e1b3f6` mengubahnya jadi TEXT.
- **Export CVE Tracker (`GET /api/cve/export`) tidak membawa logo.** Template `.xlsx` punya logo
  (`xl/media/image1.png`, di B1:H4), tetapi openpyxl hanya membaca gambar kalau Pillow terpasang dan
  `pillow` belum jadi dependency `cti-api`, jadi logo hilang tanpa error di file hasil export.
  `pillow` sekarang jadi dependency `cti-api` (`uv.lock` ikut diperbarui) dan ada test regresi di
  `tests/integration/test_cve_export_service.py`.
- **Filter Tech 0.2.1 salah menolak produk yang namanya berakhiran angka versi.** `graylog2-server`
  tidak cocok dengan tech `graylog` (juga `Log4j2` untuk `log4j`, `Struts2` untuk `struts`), jadi
  `new_cve` membuang CVE yang sah dan `reconcile_cve_tech` menandainya `DELETE`. Ketemu dari laporan
  `reconcile_cve_tech` di produksi (CVE-2026-69190). Angka yang menempel di ujung nama sekarang dianggap
  versi mayor produk yang sama; huruf yang menempel tetap produk lain (`nginxplus` bukan `nginx`).
  **Image worker harus dibangun ulang sebelum `reconcile_cve_tech` dijalankan lagi**: tool memakai
  pencocok dari image, bukan dari folder `tools/`. Jangan `--apply` dengan image 0.2.1.

- **CI di `main` merah sejak run #11 (tiga job, tiga sebab berbeda), sehingga job Deploy tidak pernah
  terpicu.** `lint`: `docs/ADDING_A_SCRAPER.md` dan `tests/unit/test_rss_illegal_xml_chars.py` belum
  ter-format (`ruff format`). `compose`: `env_file: ${CTI_ENV_FILE:-.env}` butuh `.env` yang tidak ada di
  git, sekarang job menunjuk `CTI_ENV_FILE=.env.example`. `test`: `test_golden_trendmicro` butuh Chromium
  Playwright (sekarang job `test` menjalankan `uv run playwright install --with-deps chromium`, versi
  mengikuti `uv.lock`), dan `test_article_dedup_groups` seed-nya memakai tanggal tetap sementara
  `get_dedup_groups` hanya melihat 7 hari terakhir, jadi mati sendiri sejak 2026-10-01 (sekarang seed
  dengan tanggal hari ini; `test_list_articles_dedup` tetap pinned karena snapshot-nya memuat `week`).
  Ketemu saat PR dijalankan di CI: `test_domain_defanged_regex_does_not_catastrophically_backtrack`
  memakai alarm 5 detik padahal ekstraksi domain berbiaya linear ±5 detik untuk teks uji itu (bukan
  ReDoS), jadi hasilnya mengikuti kecepatan runner. Alarm jadi 60 detik; regex tak terbatas tetap
  tertangkap. Kode produksi tidak berubah.

### Diketahui / belum dikerjakan
- **Hijau CI di `main` dan Deploy otomatis belum terbukti.** Perbaikan di atas baru diuji lokal per
  penyebab; CI penuh baru jalan setelah PR dibuat. Sampai Deploy terpicu sekali dan lolos `deploy.sh`,
  produksi hanya bisa di-update manual (`make deploy`, atau Actions > Deploy > Run workflow). Rinciannya
  di `docs/ROADMAP.md` #13.
- Usulan lanjutan Dashboard CVE dan validasi ticket: `docs/ROADMAP.md` #15-#18.

## [0.2.1] - 2026-10-06

Perbaikan pemetaan Tech di CVE Tracker. Tidak ada migrasi dan tidak ada perubahan kontrak API.

**Saat upgrade dari 0.2.0:** baris lama di `cve_tracker` yang sudah terlanjur salah (mis. Tech
`mariadb` dengan Affected "Zabbix") **tidak dibersihkan otomatis**. Scraper hanya menulis ulang CVE
yang masih lolos filter baru; CVE yang sekarang ditolak tidak diambil lagi, jadi barisnya tetap ada.
Bersihkan dengan `tools/ops/reconcile_cve_tech.py` (lihat Ditambah): jalankan dulu tanpa `--apply`
dan baca laporannya. Baris yang sudah punya ticket atau status ACK tidak pernah dihapus otomatis.

### Ditambah
- **`tools/ops/reconcile_cve_tech.py`**: menilai ulang baris `cve_tracker` dengan aturan yang sama
  dengan scraper (record MITRE diambil ulang per CVE) lalu `RETAG` ke tech lain milik client yang
  cocok, `DELETE` yang tidak cocok sama sekali, atau `REVIEW` kalau sudah punya ticket/ACK. Default
  laporan saja; `--apply` baru menulis; `--client` membatasi cakupan. Playbook: `docs/SCRAPER_MAINTENANCE.md` 4.G.

### Diperbaiki
- **CVE Tracker: kolom Tech tidak cocok dengan Affected.** `keywordSearch` NVD mencocokkan kata di
  deskripsi mana pun, jadi CVE yang cuma menyebut sebuah teknologi sambil lalu ikut tercatat di
  bawahnya: CVE Zabbix yang menyebut MariaDB muncul sebagai `mariadb`, CVE Plane yang menyebut
  GitLab sebagai `gitlab`, CVE repo Chainguard Academy sebagai `nginx`, CVE Pandora FMS sebagai
  `grafana`. Kandidat NVD/Tenable sekarang hanya dipakai kalau nama tech muncul di vendor, product,
  packageName, atau CPE record MITRE (jatuh ke ringkasan kalau CNA tidak mengisi produk).
- **CVE yang kena beberapa tech hanya menempel ke satu tech.** Dedup per `cve_id` yang global
  membuat CVE multi-produk (mis. Atlassian: Jira + Confluence + Bamboo) hanya tercatat di tech yang
  kebetulan ketemu duluan, jadi client yang hanya punya tech lain tidak pernah dapat. Sekarang tiap
  client yang punya salah satu tech terdampak dapat barisnya; client dengan beberapa tech terdampak
  tetap satu baris, dengan tech yang paling awal menurut abjad.

## [0.2.0] - 2026-10-05

Rilis hasil QA end-to-end (kode sampai UI) plus rebranding, Ticketing CVE, dan audit trail klasifikasi.

**Saat upgrade dari 0.1.0:**
1. Jalankan migrasi (`up -d` sudah menjalankan service `migrate`): revisi baru `d7b1f3a9c2e5`
   (kolom `rejected_articles.raw_enrichment`). Ambil backup Postgres dulu.
2. **Redis wajib hidup** untuk setiap request yang butuh login (cek pencabutan token).
3. **Perubahan kontrak API**: `POST /api/auth/change-password` sekarang wajib `current_password`;
   endpoint baca yang dulu publik (lihat Keamanan) sekarang butuh token -- klien eksternal
   (mis. penarik STIX) harus login.
4. Token yang terbit sebelum upgrade tetap berlaku sampai kedaluwarsa; pencabutan hanya untuk
   kejadian setelah upgrade.

### Keamanan
- **Endpoint baca yang dulu terbuka sekarang wajib login**: articles, filtered-articles, PIR,
  source reliability, TA groups, STIX, exec dashboard, newsletter source-hints. Pengecualian:
  `GET /api/ta/watchlist/navigator-layer` tetap publik (dibuka dari ATT&CK Navigator eksternal).
- **Scoping tenant**: PIR dan RFI by id dicek kepemilikan client (404 jika bukan milik client user;
  superadmin bebas).
- **Eskalasi privilege**: `admin` tidak bisa lagi membuat atau mengubah superadmin (buat user, reset
  password, ubah role, ubah client), dan tidak bisa memberi akses client yang tidak dia miliki.
- **Sesi/JWT**: token punya `jti` + `iat` dan bisa dicabut (denylist Redis) -- logout, ganti/reset
  password, dan ubah role/client mencabut sesi lama. `change-password` wajib password lama.
  `force_pw_change` ditegakkan di server (403 `Password change required` kecuali change-password,
  me, logout, policy); web menampilkan dialog ganti password yang tidak bisa ditutup.
  `POST /api/auth/init` memakai advisory lock (tidak bisa dobel).
- **Email/newsletter**: Jinja autoescape aktif (judul/ringkasan hasil scraping dan LLM tidak lagi
  jadi HTML), link artikel hanya http(s). Field HTML buatan analis (CSS/intro/footer) tetap `| safe`.
- Rate limit login atomik (tidak bisa terkunci permanen), login tidak membedakan user ada/tidak
  lewat waktu respons, upload lockfile dibaca dengan batas 2 MB, token tanpa `sub` -> 401 (bukan 500).
- Web: security header dasar (`X-Frame-Options`, `nosniff`, `Referrer-Policy`, `frame-ancestors`),
  `X-Powered-By` dimatikan, open redirect di halaman login ditutup.

### Diubah
- **Dokumentasi scraper** ditulis ulang: `docs/ADDING_A_SCRAPER.md` (step by step nambah scraper,
  diverifikasi ke kode dan prod; koreksi: tidak ada `cti-scraper new`, beat tidak hot-reload) dan
  `docs/SCRAPER_MAINTENANCE.md` (status kesehatan, playbook per masalah, rutinitas).
- **Audit trail respons LLM klasifikasi**: `raw_enrichment["classify"]` (artikel diterima
  dan ditolak) menyimpan model, `prompt_version`, dan isi mentah tiap percobaan --
  buat membandingkan keputusan valid/tidak-valid lintas revisi prompt.
- **Rebranding**: nama tampilan platform jadi **Vareon Intelligence**
  (sebelumnya Niskala Intelligence) -- judul tab, login, logo header, judul
  API/OpenAPI, template email, dan README. Identifier teknis (`cti-platform`,
  `cti_*`, nama image/container) tidak ikut berubah.

### Ditambah
- **CVE Tracker > Ticketing**: sub-view baru buat daftar semua ticket
  (cari by ticket/CVE/asset/owner, filter Remediation Status), klik baris
  buka tab Ticket di modal CVE. Backend: `GET /api/cve/tickets`.
- Web: halaman 404 dan halaman error sendiri, indikator loading saat cek sesi, kartu **Low** di
  statistik CVE.

### Diperbaiki
- **Artikel yang ditolak classifier gagal tersimpan**: `rejected_articles` tidak punya kolom
  `raw_enrichment` padahal dipakai audit trail di atas (migrasi `d7b1f3a9c2e5`).
- **`/api/cve` paginasi**: baris dobel di dua halaman dan sebagian tidak pernah tampil, karena
  urutan tanpa tie-breaker; sekarang diurut sekunder `id`.
- **Web, sesi**: redirect loop saat cookie expired/invalid (cookie dihapus sebelum ke `/login`), 401
  di tengah sesi mengarahkan ke login.
- **Web, CVE**: pencarian di-debounce 400 ms (sebelumnya satu request + "Loading..." berkedip per
  huruf), header sort dan baris tabel bisa dipakai lewat keyboard.
- **Web, a11y/layout**: label form Add User/Add Role/Reset Password terhubung ke input
  (`autocomplete="new-password"`), nav pill dan topbar tidak meluap di layar 375 px.
- **Export CVE Excel** disamain sama format logbook: kolom A "No" nomor
  urut, CVE Reported Date + Date Acknowledged jadi `YYYY-MM-DD HH:MM:SS`
  (WIB, sebelumnya tanggal doang / ISO mentah), Reported Date ambil dari
  `detected_on` jadi gak kosong lagi, Affected Version fallback ke data
  CVE kalau ticket belum ada, baris diurut `detected_on` naik.

### Diketahui / belum dikerjakan
- `GET /api/ta/watchlist/navigator-layer` masih publik dan membaca watchlist client mana pun lewat
  header `X-Client-ID`; butuh keputusan karena dipakai Navigator eksternal.
- IOC duplikat karena bentuk defang berbeda (`1.2.3[.]4` vs `1.2.3.4`) -- butuh migrasi data.
- CSP penuh dan HSTS belum dipasang.

## [0.1.0] - 2026-09-18

Revamp platform CTI dari dua repo terpisah (`ScraperNews` + `ScraperNewsWeb`,
Mongo) jadi satu monorepo (`cti-platform`, Postgres + Celery + FastAPI).
Masih dalam pengerjaan aktif -- lihat `docs/PROGRESS.md` buat status
per-fase yang selalu up to date.

### Selesai
- **Fase 0-2**: prep (rotasi secret, arsip data lama), skeleton monorepo
  (`uv` workspace, CI), skema Postgres penuh (`cti-core`) gantiin 38+
  collection Mongo.
- **Fase 3-4**: framework scraper plugin (`BaseScraper` + 4 family) +
  migrasi ~100 scraper aktif, verifikasi golden-test lawan feed live.
- **Fase 5**: `cti-enrich` -- pipeline enrichment artikel (klasifikasi,
  ringkasan, ekstraksi TTP/IOC, skoring, routing), IOC extractor + LLM
  client disatukan (gantiin 4 salinan lama). Ketemu 1 bug ReDoS lama yang
  ikut kebawa dari sistem lama + 3 gap reliability LLM gateway baru.
- **Fase 6**: Celery worker + beat -- scrape/enrich task terjadwal
  otomatis dari registry scraper, rate limit per-domain, verified live
  end-to-end (scrape -> sink -> enrich -> persist).
- **Fase 7 (jalan)**: `apps/api` (FastAPI) -- auth JWT/RBAC/multi-tenant,
  dan porting bertahap router lama ke repository Postgres (`auth`,
  `clients`, `roles`, `articles`, `iocs`, `techstack`, `cve`, `tweets`,
  `monitored_accounts`, `ransomware` kelar; sisanya nyusul).

### Belum
- `apps/web` (Next.js, Fase 8), control plane scraper (Fase 9), cutover
  ke produksi (Fase 10).
