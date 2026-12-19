# Ninja Sage · Mission Runner

Login, pemilihan karakter dan **mission loop API sudah berjalan tanpa browser atau EXE game**. Kontrol mengikuti aplikasi di `D:/NH/ninja`: **Sekali (1x)**, **Loop 3x**, **Loop 10x**, **Until Stop**, **Start** dan **Stop**, beserta tabel hasil setiap clear.

1. Jalankan **`02-Start.bat`**. Pada penggunaan pertama, launcher memasang runtime dan dependensi lokal; internet diperlukan. `01-Install.bat` menjalankan setup terpisah.
2. Masukkan akun lalu klik **Masuk**. Password langsung dikosongkan dari kolom dan tidak disimpan ke berkas. Sesi hanya berada di memori.
3. Karakter pertama dimuat otomatis. Gunakan dropdown karakter jika akun memiliki beberapa karakter.
4. Pilih kategori, lalu buka dropdown **Mission**. Semua misi kategori tersebut tetap ditampilkan. Misi di atas level karakter berwarna abu-abu dan tidak bisa dipilih sampai profil karakter mencapai syarat level. Misi cukup level yang masih `[Terkunci]` bisa dipilih untuk melihat alasan kompatibilitas; **Start** tetap nonaktif. Misi TP yang sudah di-clear hari ini tampil abu-abu **[Selesai hari ini]** dan terbuka lagi besok (dicatat lokal di `daily-clears.json`, per karakter).
5. Pilih **Sekali (1x)** (untuk mission berjatah seperti TP), **Loop 3x**, **Loop 10x**, atau **Until Stop**, lalu klik **Start**. Jika pengecekan ulang menghalangi Start, alasan tampil di status. Login tidak memulai mission otomatis. Pada mode **Until Stop**, jika server menolak memberi kode battle, runner mencoba lagi 2 kali dengan jeda 8 detik (Stop tetap bisa membatalkan jeda), lalu pindah ke misi lain di kategori yang sama. Khusus misi **TP**, penolakan server langsung menghentikan runner tanpa retry dan tanpa pindah misi (jatahnya terbatas). Khusus balasan **429 (rate limit)**, runner tidak berpindah misi: ia menunggu 60 detik, lalu 120, 240, 480, maksimal 600 detik, dan terus mencoba misi yang sama sampai berhasil atau Anda menekan **Stop**. Saat kena 429, runner tidak mengirim permintaan profil tambahan (permintaan itu juga akan kena limit). 429 pada permintaan yang aman diulang (Start, baca profil, status hunting) dianggap throttle, **bukan sesi mati** — jadi bot menunggu, bukan login ulang. 429 pada Finish tetap dianggap hasil belum pasti dan runner dikunci. Antar clear ada jeda **5 detik** (ubah dengan environment `NH_MISSION_GAP`) supaya run panjang tidak menabrak limit; waktu tunggu 429 tetap dipakai.
6. Klik **Stop** untuk berhenti setelah mission aktif serta verifikasi server selesai. Menutup jendela saat operasi aktif juga menunggu penyelesaiannya.

### Urutan otomatis setelah login

Setelah login (dan setiap login ulang otomatis) bot menjalankan urutan ini sendiri:

1. **Misi TP** yang belum selesai hari ini, urut katalog 1,3,1,3 — slot ke-2 di setiap kelompok tiga (Loot Gathering 2 / Forest Campers 2) khusus premium, jadi dilewati.
2. **Auto Eudemon sampai Lv 80** (boss di atas 80 dilewati; kalau semua jatah 0x, tahap ini selesai tanpa menunggu reset).
3. **Until Stop misi grade A level 60 terakhir** di katalog.

Perhitungan "hari" memakai jam perangkat: reset harian dianggap pukul **14:00 lokal** (`NH_RESET_HOUR` untuk mengubah). Sebelum 14:00 status clear masih milik hari sebelumnya, jadi TP tidak dijalankan ulang. Karena itu, setelah relogin bot membaca jam dulu: TP masih tersedia → TP → Eudemon → misi A Lv 60; TP sudah clear → langsung misi A Lv 60 Until Stop. Stop kapan pun menghentikan seluruh urutan.

### Exam Senior Ninja Tutor (Lv 80)

Auto Exam punya pilihan **Senior Ninja Tutor** (6 stage, 13 chapter). Datanya mengikuti klien resmi: `getData`/`startStage` memakai urutan argumen `char_id, session`, chapter diambil dari data server, `finishStage` mengirim `[char_id, session, chapter, []]` dengan id 25,27,29,31,33,35, dan gelar diambil lewat `promoteToNinjaTutor` setelah chapter 12 selesai. Belum diuji live.

### Sesi, login ulang, dan log

- Login pertama menyimpan username/password ke `login.json` di folder aplikasi (plaintext, `chmod 600`, sudah masuk `.gitignore`, tidak pernah ikut ke GitHub) supaya aplikasi bisa langsung mengisi kolom login. Hapus `login.json` kalau ingin melupakan akun. Kredensial juga disimpan di memori untuk login ulang otomatis.
- Timeout koneksi (curl 28 / `Operation timed out`) diperlakukan sebagai sesi bermasalah: bot jeda 10 detik, login ulang otomatis, lalu melanjutkan operasi (Until Stop mengulang misi yang sama; hasil battle terakhir dianggap belum pasti, jadi clear bisa terjadi sekali lagi di server). Timeout saat Finish tidak pernah dicoba ulang dalam sesi yang sama.
- Jika sesi tiba-tiba diputus server (alert "silahkan login ulang, jangan jalankan misi"), `Sesi tidak dapat diverifikasi... login ulang`, `Profil berubah setelah Start ditolak`, `Sesi misi terkunci`, atau runner terkunci, bot memberi jeda **10 detik** lalu login ulang otomatis (maksimal 5 percobaan). Setelah pulih, operasi yang terputus dilanjutkan otomatis: **Until Stop** melanjutkan misi yang sama (misinya memang belum tuntas), Hunt/Auto Eudemon melanjutkan target yang sama. Mode 1x/3x/10x tidak diulang; misi yang hasilnya tidak pasti tetap tidak diulang.
- Teks log di bagian bawah jendela bisa diblok dengan mouse lalu **Ctrl+C** untuk dikirim/di-paste. Tabel log memakai lebar penuh jendela. Tombol **Bersihkan Log** mengosongkan tabel tanpa menghentikan bot.

Tabel menampilkan jumlah clear, mission, durasi API, XP/gold yang diterima, level, **sisa XP menuju level berikutnya** dan saldo gold. Sisa XP dihitung dari tabel ExpManager klien resmi (contoh Lv 2 XP 71 → sisa 233); label profil di atas juga menampilkan sisa XP, bukan XP mentah. Clear dihitung setelah finish diterima dan profil cocok dengan reward server. Profil diperiksa lagi pada akhir loop. Rate limit 429 berasal dari server, bukan jatah harian. Jika server menolak Start, runner memverifikasi ulang profil dulu: bila sesi/profil masih valid dan tidak berubah, battle dianggap belum dimulai sehingga aman dicoba lagi; bila profil tidak bisa dibaca, runner berhenti dan meminta login ulang. Hasil finish yang tidak pasti tetap tidak diulang otomatis. Jangan ulang misi yang sama sebelum memeriksa status misi, XP, dan gold di klien resmi.

## Exam Chunin/Jounin/Special Jounin

Exam bukan misi biasa dan tidak ada di katalog `mission.bin`. Panel **Exam** di bawah tombol loop menyediakan pilihan **Chunin/Jounin** (Stage 1–5) dan **Special Jounin** (Stage 1–13), pilihan **Class** untuk Special Jounin, lalu tombol **Auto Exam**:

- Runner membaca status stage lewat `ChuninExam.getData` / `JouninExam.getData` / `SpecialJouninExam.getData`.
- Stage yang sudah selesai dilewati; stage yang sedang terbuka dijalankan berurutan sampai stage yang dipilih.
- Hasil tiap stage dikirim lewat `finishStage` dengan nilai yang sama seperti klien resmi (jawaban kuis, jumlah scroll/segel, daftar musuh; Special Jounin memakai payload `[]` dan nomor chapter 11–23), lalu status dibaca ulang untuk memastikan stage selesai.
- Jika semua stage selesai dan gelar belum diambil, `promoteToChunin` / `promoteToJounin` / `promoteToSpecialJounin` dipanggil. Special Jounin memakai skill class yang dipilih: Intelligence (`skill_4002`), Surprise Attack (`skill_4004`), Sensor (`skill_4001`), Heavy Attack (`skill_4003`), Medical (`skill_4000`); promosi dilewati bila karakter sudah punya class.
- Exam terbuka di klien pada level 20 (Chunin), 40 (Jounin), 60 (Special Jounin), dan 80 (Ninja Tutor, belum didukung).

**Peringatan:** battle exam berjalan hanya di klien dan server tidak menerima hasil pertarungan; Auto Exam melaporkan stage selesai tanpa memutar kuis/map/battle. Ini melewati konten exam dan berisiko ditandai server. Gunakan dengan sadar risiko pada akun sendiri.

## Hunting House & Eudemon Garden

Panel **Hunt** di bawah Exam dipakai untuk farming material Eudemon/Hunting:

- Pilih sumber **Hunting House** atau **Eudemon**; daftar target dibaca dari server saat login/karakter diganti dan bisa dimuat ulang dengan mengganti sumber.
- Hunting House memakai `W7zr7ibEo1oo` (status zona), `YJnehZL7yHr8` (start zona) dan `0HexSxz1cWHM` (finish); Eudemon memakai `pVRcjs55z9uP`, `RyC3uUaQgYvm` dan `woRENzcRDAAK`. Hash `sha256` start dicek terhadap beberapa urutan yang dipakai klien; bila tidak cocok, status menampilkan peringatan dan finish tetap dikirim dengan urutan `value + char_id + code` (urutan yang dipakai `Battle.as`).
- Daftar boss Eudemon beserta level dan drop-nya dibaca dari `gamedata.bin` (`eudemon.bosses`); sisa jatah per boss berasal dari respons server dan label `sisa Nx` berkurang tiap berburu yang terkonfirmasi (3x → 2x → 1x → 0x).
- Tombol **Hunt** mengulang boss terpilih sampai jatah/Kari Badge habis, server menolak, atau **Stop** ditekan (maksimal 40 per sesi). Log per berburu menampilkan +XP/+Gold; status akhir menyebutkan alasan bila 0 berburu terkonfirmasi. Setiap finish yang tidak terkonfirmasi mengunci runner sampai login ulang.
- Kena **429 / rate limit** (start, status, atau finish): bot tidak menganggap jatah habis. Start/status diulang otomatis dengan jeda 60 → 120 → 240 → 480 → 600 detik sampai berhasil atau Stop; finish yang kena 429 tetap dianggap tidak pasti (runner terkunci, cek klien resmi).
- **Auto Eudemon** (tombol di samping Hunt) menjalankan boss dari level terendah: habiskan jatah tiap boss (10 → 20 → 25 → 30 → 40 → 50 → 55 → 60 → 70 → 80 → 90), lewati boss yang sudah 0x, dan bila semua yang bisa dilawan sudah 0x bot menunggu reset (cek tiap 5 menit) lalu mulai lagi dari boss terendah. Boss di atas level karakter yang masih punya jatah menghentikan bot dengan log `Level belum cukup: ... butuh Lv X, karakter Lv Y`.
- Reward/hasil akhir tetap ditentukan server; bot hanya mengirim start + finish yang sama seperti klien.

## Dukungan saat ini

Simulator tidak lagi mengunci Start karena perlengkapan atau efek battle. Semua senjata diterima (damage dari `library.bin`; senjata yang tidak ada di library memakai damage minimum 1), semua back item/accessory/baju/rambut boleh dipakai, dan bonus set diabaikan. Efek senjata/gear dan efek musuh yang belum dimodelkan juga **diabaikan**, bukan ditolak; hanya `blind`/`darkness` dan cooldown serangan musuh yang benar-benar disimulasikan. Pet, talent, senjutsu dan class diabaikan. Fire jutsu serangan tunggal tanpa efek tambahan, serangan senjata, cooldown/chakra, agility, dodge, critical, combustion dan reactive force tetap dihitung.

Karena efek yang tidak dimodelkan diabaikan, perkiraan damage bisa lebih rendah dari pertarungan asli. Semua grade yang punya daftar musuh (C/B/A/TP/S/SS/Daily, termasuk Premium) sekarang bisa dijalankan; keputusan akhir tetap di server. Musuh dengan `calculation` (training) memakai HP/agility yang diskalakan sesuai level karakter, sama seperti klien. Karena efek pet/talent/gear yang tidak dimodelkan, hasil simulasi bisa kalah; kondisi kalah **tidak lagi mengunci Start** — runner tetap mengirim Start/Finish dan server yang menentukan. Start hanya ditolak bila level karakter kurang atau daftar musuh kosong (mission mini-game memakai method berbeda).

Pada karakter level 2 yang diuji, `msn_1` dan `msn_2` memenuhi pemeriksaan awal. **Loop 3x `msn_1` (Hardworking Ninja) berhasil diuji langsung: tiga clear, +60 XP dan +60 gold; profil akhir cocok dengan server.** Ini membuktikan mission tersebut, bukan seluruh katalog. Loop 10x dan Until Stop diperiksa dengan tes lokal.

Berkas `.investigasi/NinjaSage.swf` diperlukan untuk verifikasi profil klien sebelum login. Jangan dihapus atau diganti sembarangan.

Tes lokal: `.runtime\Scripts\python.exe -m unittest test_sage_api test_sage_login test_sage_runner test_sage_exam -v`.
