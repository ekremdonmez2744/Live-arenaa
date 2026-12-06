# LIVE ARENA — ilk prototip

Bu proje, TikTok LIVE yorumlarını üçüncü taraf TikTokLive Python kütüphanesiyle okumayı deneyen bir prototiptir.

## Özellikler
- TikTok kullanıcı adı `ekrmdnmz` varsayılan gelir.
- Yorum tam olarak A veya B ise cevap kabul edilir.
- Her kullanıcı her soru için yalnızca bir cevap hakkına sahiptir.
- Doğru cevap 10 puan kazandırır.
- Soru 30 saniyede bir otomatik değişir.
- İlk 20 yarışmacı puana göre sıralanır.
- Başlangıç ve puan sıfırlama yönetici PIN'i ister.

## Önemli sınırlar
- Bu, TikTok'un resmî API'si değildir. TikTok'un iç Webcast bağlantısını kullanan, tersine mühendislikle geliştirilmiş üçüncü taraf bir kütüphanedir. TikTok bunu değiştirebilir; bağlantı her yayın/hesap/bölgede çalışmayabilir.
- GitHub dosyaları saklar; uygulamayı tek başına çalıştırmaz. Uygulama için Python 3.10+ çalıştırabilen, sürekli açık bir sunucu gerekir.
- Bu prototip ilk test içindir; herkese açık üretim yayınına almadan önce güvenlik, kalıcı veritabanı, bağlantı kesilmesi/yeniden bağlanma, moderasyon ve lisans incelemesi gerekir.
- Yorum okuma izni/uyumluluğu konusunda TikTok kurallarını ayrıca kontrol edin.

## Çalıştırma
1. Python 3.10 veya üzerini kurun.
2. `pip install -r requirements.txt`
3. `ADMIN_PIN` ve `TIKTOK_USERNAME` ortam değişkenlerini ayarlayın.
4. `python app.py`
5. Tarayıcıda `http://127.0.0.1:5000` açın.
6. Varsayılan PIN `change-me` değerini kullanmayın; kendinize özel güçlü bir PIN belirleyin.
7. TikTok hesabında canlı yayın başladıktan sonra panelden **Sistemi başlat** seçeneğine basın.

## Sorular
Sorular `questions.json` içindedir. Her soruda `question`, `A`, `B`, `correct` alanları bulunmalıdır. `correct` yalnızca `A` veya `B` olabilir.

## Puan dosyası
Puanlar `scores.json` dosyasına kaydedilir. Bu dosya çalışma sırasında otomatik oluşturulur.
