# GeoRehber Risk & Uygunluk Analizi (GeoRehber Risk & Suitability Analysis)

Rasterları puanlayıp ağırlıklandırarak tek bir risk veya uygunluk haritası üreten QGIS eklentisi (ağırlıklı çakıştırma, weighted overlay).

![Örnek sonuç](docs/ornek_sonuc.png)

## Özellikler

- Tüm kriterler seçilen hedef CRS'e ve ortak bir ızgaraya dönüştürülür, çalışma alanı poligonuna göre kesilir. Çözünürlük varsayılan olarak girdilerin en incesidir ve değiştirilebilir.
- Sürekli rasterlar doğal kırılmalar (Jenks), quantile veya eşit aralıkla sınıflandırılır. Sınıf sınırları tablodan düzenlenebilir; ilk ve son sınıf uç değerleri de kapsar.
- Kategorik rasterlar kod kod puanlanır. Yalnızca NoData değeri hariç tutulur (0 kodu da puanlanabilir). Raster öznitelik tablosundaki (RAT) sınıf adları gösterilir. 50'den fazla farklı değeri olan rasterlar kategorik olarak kullanılamaz.
- Puanlar ondalıklı olabilir; puan aralığı ayarlanabilir (varsayılan 1-5). "Puanları ters çevir" ile risk ve uygunluk yönü kolayca değiştirilir.
- Ağırlıklar yüzde olarak girilir; toplam canlı gösterilir, "Eşit dağıt" ile paylaştırılır.
- Varsayılan olarak herhangi bir kriterde verisi olmayan piksel sonuçta NoData olur. İstenirse "Eksik kriterleri yok say" ile kalan kriterlerle puanlanır.
- Çalıştırmadan önce özet sayfası gösterilir. Ayarlar JSON dosyasına kaydedilip yüklenebilir.
- Sonuç GeoTIFF olarak kaydedilir ve "Çok düşük"ten "Çok yüksek"e beş sınıfla, renk körlüğüne uygun bir paletle gösterilir.
- İşlem arka planda, bloklar halinde çalışır; ilerleme çubuğu ve İptal düğmesi vardır. İptal edilirse yarım dosyalar silinir.
- Projedeki katmanlar, seçim ve proje CRS'i değiştirilmez.

| Sınıflar ve puanlar | Özet |
|---|---|
| ![Sınıflar](docs/siniflar.png) | ![Özet](docs/ozet.png) |

## Kurulum

- QGIS içinden: Eklentiler > Eklentileri Yönet ve Kur > "GeoRehber" araması (resmî depoda yayımlandıktan sonra).
- ZIP ile: [Releases](https://github.com/georehber/qgis-risk-suitability/releases) sayfasındaki ZIP dosyası, Eklentiler > Eklentileri Yönet ve Kur > ZIP'ten Kur.

Gereksinim: QGIS 3.34 veya üstü, QGIS 4.x. Ek Python paketi gerekmez; yalnızca QGIS ile gelen GDAL ve NumPy kullanılır.

## Kullanım

1. GeoRehber > Risk & Uygunluk Analizi
2. **Kriterler:** Analize girecek rasterlar ve bantları seçilir.
3. **Çalışma alanı ve ayarlar:** Çalışma alanı poligonu, hedef CRS, çözünürlük, puan aralığı ve sonuç dosyası.
4. **Sınıflar ve puanlar:** Her kriter için tür, sınıflama yöntemi, sınıf sayısı ve puanlar.
5. **Ağırlıklar:** Toplam %100 olacak şekilde.
6. **Özet:** Kontrol edilir, Çalıştır. Sonuç "GeoRehber – Risk & Uygunluk" grubuna eklenir.

Hesaplama: her piksel için `Σ (puan × ağırlık) / Σ ağırlık`.

## Sonraki sürümler için

- AHP (Analitik Hiyerarşi Süreci) ikili karşılaştırma ile ağırlık hesaplama.

## Geliştirme

```
pytest tests
python-qgis.bat tests\qgis_integration.py
python scripts/build_zip.py
```

## Lisans

GPL-2.0-or-later. Bkz. [LICENSE](LICENSE).

## English

QGIS plugin for raster based risk and suitability analysis (weighted overlay). All criteria are reprojected to a common grid in the target CRS and clipped to a study area. Continuous rasters are classified with natural breaks (Jenks), quantiles or equal intervals; categorical rasters are scored code by code. Decimal scores, configurable score range, live weight total, NoData by default where any criterion is missing, summary page, JSON settings, five-class colour-blind friendly result, background block processing with progress and cancel. QGIS 3.34+ and 4.x, no extra Python packages.
