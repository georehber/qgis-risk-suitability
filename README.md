# GeoRehber Risk & Uygunluk Analizi (GeoRehber Risk & Suitability Analysis)

Rasterları puanlayıp ağırlıklandırarak tek bir risk veya uygunluk haritası üreten QGIS eklentisi (ağırlıklı çakıştırma, weighted overlay).

![Örnek sonuç](docs/ornek_sonuc.png)

## Özellikler

- Tüm kriterler seçilen hedef CRS'e ve ortak bir ızgaraya dönüştürülür, çalışma alanı poligonuna göre kesilir. Çözünürlük varsayılan olarak girdilerin en incesidir ve değiştirilebilir.
- Sürekli rasterlar doğal kırılmalar (Jenks), quantile veya eşit aralıkla sınıflandırılır. Sınıf sınırları tablodan düzenlenebilir; ilk ve son sınıf uç değerleri de kapsar.
- Kategorik rasterlar kod kod puanlanır. Yalnızca NoData değeri hariç tutulur (0 kodu da puanlanabilir). Raster öznitelik tablosundaki (RAT) sınıf adları gösterilir. 50'den fazla farklı değeri olan rasterlar kategorik olarak kullanılamaz.
- Puanlar ondalıklı olabilir; puan aralığı ayarlanabilir (varsayılan 1-5). "Puanları ters çevir" ile risk ve uygunluk yönü kolayca değiştirilir.
- Ağırlıklar yüzde olarak girilir; toplam canlı gösterilir, "Eşit dağıt" ile paylaştırılır.
- **AHP:** Ağırlıklar ikili karşılaştırmayla hesaplanabilir (2-10 kriter, Saaty 1-9 ölçeği, özvektör yöntemi). Tutarlılık oranı canlı gösterilir; 0,10'u aşarsa tutarlılığı en çok düzeltecek satır önerilir, değişiklik kullanıcıya bırakılır.
- **Ağırlık duyarlılığı:** Her ağırlık sırayla azaltılıp artırılır, sınıfı değişen piksellerin oranı raporlanır.
- **Yöntem raporu:** Ayarlar, ağırlıklar, AHP matrisi, sınıf alanları ve kaynaklar sonuç rasterının yanına HTML olarak kaydedilir.
- Harita türü seçilir: uygunlukta yüksek puan yeşil, riskte kırmızı gösterilir.
- Varsayılan olarak herhangi bir kriterde verisi olmayan piksel sonuçta NoData olur. İstenirse "Eksik kriterleri yok say" ile kalan kriterlerle puanlanır.
- Çalıştırmadan önce özet sayfası gösterilir. Ayarlar JSON dosyasına kaydedilip yüklenebilir.
- Sonuç GeoTIFF olarak kaydedilir ve "Çok düşük"ten "Çok yüksek"e beş sınıfla, renk körlüğüne uygun bir paletle gösterilir.
- İşlem arka planda, bloklar halinde çalışır; ilerleme çubuğu ve İptal düğmesi vardır. İptal edilirse yarım dosyalar silinir.
- Arayüz, sonuç lejantı ve rapor Türkçe veya İngilizcedir. Dil, pencerenin altındaki English / Türkçe bağlantısından değişir; girilen ayarlar korunur.
- Projedeki katmanlar, seçim ve proje CRS'i değiştirilmez.

| Sınıflar ve puanlar | Özet |
|---|---|
| ![Sınıflar](docs/siniflar.png) | ![Özet](docs/ozet.png) |

## Kurulum

- QGIS içinden: Eklentiler > Eklentileri Yönet ve Kur > "GeoRehber" araması.
- ZIP ile: [Releases](https://github.com/georehber/qgis-risk-suitability/releases) sayfasındaki ZIP dosyası, Eklentiler > Eklentileri Yönet ve Kur > ZIP'ten Kur.

Gereksinim: QGIS 3.34 veya üstü, QGIS 4.x. Ek Python paketi gerekmez; yalnızca QGIS ile gelen GDAL ve NumPy kullanılır.

## Kullanım

1. GeoRehber > Risk & Uygunluk Analizi
2. **Kriterler:** Analize girecek rasterlar ve bantları seçilir.
3. **Çalışma alanı ve ayarlar:** Çalışma alanı poligonu, hedef CRS, çözünürlük, puan aralığı ve sonuç dosyası.
4. **Sınıflar ve puanlar:** Her kriter için tür, sınıflama yöntemi, sınıf sayısı ve puanlar.
5. **Ağırlıklar:** Elle, toplam %100 olacak şekilde veya "AHP ile hesapla" düğmesiyle.
6. **Özet:** Kontrol edilir, Çalıştır. Sonuç "GeoRehber – Risk & Uygunluk" grubuna eklenir.

Hesaplama: her piksel için `Σ (puan × ağırlık) / Σ ağırlık`.

## AHP yöntemi

![AHP penceresi](docs/ahp.png)

Ağırlıklar, karşılaştırma matrisinin en büyük özdeğerine (λmax) karşılık gelen özvektördür. `CI = (λmax - n) / (n - 1)`, `CR = CI / RI`. CR 0,10 veya altındaysa karşılaştırmalar tutarlı kabul edilir.

| n | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|
| RI | 0,5245 | 0,884 | 1,109 | 1,249 | 1,341 | 1,404 | 1,451 | 1,486 |

Hesap, Saaty'nin yayımladığı dört örnek matrisle test edilir (`tests/test_ahp.py`).

- Saaty, T. L. (2008). Decision making with the analytic hierarchy process. International Journal of Services Sciences, 1(1), 83-98.
- Ágoston, K. C., Csató, L. (2021). Inconsistency thresholds for incomplete pairwise comparison matrices. [arXiv:2102.10558](https://arxiv.org/abs/2102.10558) (RI, n = 4-10)
- Çoban, V. (2023). Analysis of Consistency Indices of Pairwise Comparison Methods. [doi:10.18185/erzifbed.1241221](https://doi.org/10.18185/erzifbed.1241221) (RI, n = 3)
- Chen, Y., Yu, J., Khan, S. (2010). Spatial sensitivity analysis of multi-criteria weights in GIS-based land suitability evaluation. [doi:10.1016/j.envsoft.2010.06.001](https://doi.org/10.1016/j.envsoft.2010.06.001)

## Geliştirme

```
pytest tests
python-qgis.bat tests\qgis_integration.py
python scripts/build_zip.py
```

## Lisans

GPL-2.0-or-later. Bkz. [LICENSE](LICENSE).

## English

![English interface](docs/english.png)

QGIS plugin for raster based risk and suitability analysis (weighted overlay). All criteria are reprojected to a common grid in the target CRS and clipped to a study area. Continuous rasters are classified with natural breaks (Jenks), quantiles or equal intervals; categorical rasters are scored code by code. Weights can be entered by hand or derived with AHP pairwise comparison (principal eigenvector, consistency ratio). Optional one-at-a-time weight sensitivity and HTML method report. Decimal scores, configurable score range, live weight total, NoData by default where any criterion is missing, summary page, JSON settings, five-class colour-blind friendly result, background block processing with progress and cancel. The interface, legend and report are available in English and Turkish; switch with the link at the bottom of the window. QGIS 3.34+ and 4.x, no extra Python packages.
