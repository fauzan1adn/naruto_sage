# Investigasi Ninja Sage

## Status terbaru — 9 Desember 2026

**Login, pemilihan karakter dan loop mission melalui API sudah berjalan.** Uji live terakhir menjalankan Loop 3x `msn_1` (Hardworking Ninja): tiga finish diterima, +60 XP dan +60 gold, diikuti pembacaan profil akhir yang sesuai. Browser dan EXE game tidak digunakan. UI mengikuti kontrol aplikasi referensi: Loop 3x/10x/Until Stop, Start/Stop dan log per clear.

Password tidak disimpan oleh aplikasi; kolomnya dikosongkan ketika Login diklik. UID dan session key hanya berada di memori. Tidak ada respons autentikasi mentah yang dicetak atau disimpan oleh aplikasi. Jangan mencetak argumen login, hasil autentikasi, atau data sesi saat debugging.

## Protokol yang sudah teridentifikasi

- Gateway AMF: `https://play.ninjasage.id/arnf`.
- Pemeriksaan versi: `8zLnZM6RWY6oyPtW.8s2Ta7Ceejaj`.
- Login: `8zLnZM6RWY6oyPtW.OEHngO93Iyg6`.
- Daftar karakter: `8zLnZM6RWY6oyPtW.gxhgIpd77uOV`.
- Profil/masuk karakter: `8zLnZM6RWY6oyPtW.8NdS4K5frDXk`.
- Start mission: `fuibT2JjslH3Bop4.V6O6ozj6VApW`; finish: `fuibT2JjslH3Bop4.MEdycJA0XtIK`.
- Start memakai ID musuh, string HP/agility asli dari katalog, agility pemain dan SHA-256. Finish memakai battle code, total damage simulasi termasuk overkill, SHA-256, metadata atribut/perlengkapan, panjang SWF skill terpasang dan parameter integritas klien. Format berasal dari source Ninja Sage, bukan proof bot Ninja Saga.
- Request mengikuti `NetConnection.call(method, responder, args)`: satu array argumen di dalam body AMF.
- Password memakai AES-CBC, UTF-8, padding PKCS7, dan Base64. Seed dan kunci login diperoleh dari pemeriksaan versi.
- Respons AMF dibungkus AES-ECB per field dengan prefix `nsge:` (hex). Server sejak 2026-12-14 memakai padding **PKCS#7**; balasan lama berakhir dengan byte NUL. `sage_api.decode_response` menerima keduanya lalu melakukan `json.loads` bila memungkinkan.
- Parameter integritas mengikuti `Library.getItemInfo('duar')`, aturan bitwise int32 ActionScript dan generator PM_PRNG. Panjang password mengikuti UTF-16. Rumus dan generator dicocokkan dengan JavaScript menggunakan data fixture.
- SWF publik yang diperiksa: `https://ns-assets.ninjasage.id/static/releases/cdn/assets/NinjaSage.swf`, panjang 15.431.011 byte, SHA-256 `b93529e58e4118ee13a67809f776390c18d8eac5cd8d67822ddf72cf403c4d5d`. Label internalnya `Public 0.64.6`; login server menerima parameter yang berasal dari klien ini dalam pengujian terakhir. Jangan menganggap semua versi klien kompatibel; aplikasi memeriksa hash berkas sebelum login.
- Library publik: `https://ns-assets.ninjasage.id/static/lib/library.bin`. Data dibaca ulang sebelum login.
- Request login dan karakter tidak dicoba ulang otomatis setelah penolakan atau hasil tidak pasti. UI membedakan login ditolak dengan login diterima tetapi daftar karakter gagal dibaca.

## Aplikasi dan validasi

`02-Start.bat` membuka aplikasi desktop melalui runtime Python lokal; tidak membuka web atau EXE game. `01-Install.bat` menjalankan setup secara terpisah. Dependensi adalah curl_cffi, Py3AMF dan PyCryptodome.

Tes lokal mencakup transport/login, cooldown dan fallback senjata, overkill, penolakan efek yang belum didukung, kekalahan simulasi, loop 3x/10x, Stop kooperatif, penolakan tanpa retry dan verifikasi profil sebelum menghitung clear. Login, profil dan Loop 3x Hardworking Ninja sudah diuji live. Ujian dan event belum dijalankan. LSP Python sebelumnya tidak tersedia di lingkungan ini.

## Mission dan pekerjaan berikutnya

Katalog `https://ns-assets.ninjasage.id/static/lib/mission.bin` memuat 89 entri, dengan 77 mission terlihat saat pemeriksaan. UI memfilter menurut kategori, level karakter, perlengkapan dan dukungan model battle. Pada karakter level 2 dengan gear awal, `msn_1` dan `msn_2` lolos pemeriksaan awal; hanya `msn_1` yang diuji live.

Implementasi saat ini sengaja membatasi simulator pada solo gear awal serta musuh tanpa efek/AI khusus. Fire skill tanpa efek tambahan digunakan jika tersedia, senjata sebagai fallback. Pet, talent, senjutsu, class, gear lain/set bonus, Premium, S dan Daily belum didukung. Perluasan harus menambahkan aturan dari source Ninja Sage sebelum membuka mission/perlengkapan tersebut. Stop dan penutupan jendela menunggu mission aktif serta verifikasi akhir; tidak ada retry otomatis pada hasil tidak pasti.

## Riwayat akses klien

Halaman `/play` memuat iframe `https://516626bf8a5006ecce180.ninjasage.id/?flash=false`. HTTP langsung pernah kosong, tetapi browser berhasil memuat Ruffle setelah ditunggu. Klien web menggunakan `sage:embedded` pada Ruffle yang dimodifikasi. Layar web menampilkan Public 0.70; kesetaraan penuh dengan SWF statis tidak dibuktikan. Login panel situs dengan CSRF/reCAPTCHA adalah alur berbeda dari login game AMF.

EXE yang diberikan pengguna berada di folder ini. SWF publik dan source hasil dekompilasi disimpan dalam `.investigasi`; berkas ini bukan kode bot Ninja Saga lama.
