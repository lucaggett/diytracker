# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/lucaggett/diytracker/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                        |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|-------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| diytracker/\_\_init\_\_.py                  |        0 |        0 |        0 |        0 |    100% |           |
| diytracker/app.py                           |      132 |       15 |       14 |        3 |     82% |61-65, 74-75, 114, 151-152, 161-162, 196-198 |
| diytracker/blueprints/\_\_init\_\_.py       |        0 |        0 |        0 |        0 |    100% |           |
| diytracker/blueprints/admin.py              |      760 |       74 |      170 |       30 |     87% |143, 148-155, 278, 340, 344-345, 382-383, 386, 400-403, 422, 507, 556-\>561, 605-\>621, 607, 665-677, 688-691, 754-\>762, 759, 760-\>756, 764, 869, 923-\>915, 932-\>936, 966-967, 996-997, 1009-1011, 1012-\>1015, 1022-1033, 1040-1046, 1083-\>1081, 1107-1109, 1140-\>1142, 1152-1153, 1229, 1269, 1293-1299, 1318, 1405, 1415-\>1417, 1426, 1434-\>1436 |
| diytracker/blueprints/api.py                |       86 |        1 |       18 |        0 |     99% |        41 |
| diytracker/blueprints/auth.py               |       54 |        5 |       18 |        3 |     86% |71, 76-78, 80 |
| diytracker/blueprints/band.py               |       80 |        5 |       24 |        5 |     90% |38, 50, 69, 162, 166 |
| diytracker/blueprints/public.py             |      534 |        5 |      146 |        2 |     99% |309-311, 434, 599-\>601, 1415 |
| diytracker/blueprints/submissions.py        |      299 |       18 |       76 |        8 |     93% |118-\>120, 204-205, 248-249, 276-\>279, 304, 322, 378, 386-388, 465, 505, 509-511, 528-\>538, 534-536 |
| diytracker/cli.py                           |      399 |      146 |      114 |        8 |     64% |64, 75-88, 127, 143-150, 172, 205-226, 280-\>288, 335-343, 350-412, 455, 474, 511-512, 552-687, 715, 749, 756-758 |
| diytracker/config.py                        |       62 |       17 |        4 |        0 |     71% |23, 87-114 |
| diytracker/forms.py                         |      204 |        1 |        8 |        1 |     99% |       141 |
| diytracker/models.py                        |      395 |       16 |        4 |        1 |     96% |50-\>exit, 134, 242, 382, 403, 437, 470, 502, 612, 715, 742, 758, 777, 794, 816, 837, 862 |
| diytracker/paths.py                         |       13 |        0 |        2 |        0 |    100% |           |
| diytracker/services/\_\_init\_\_.py         |        0 |        0 |        0 |        0 |    100% |           |
| diytracker/services/abuse.py                |       23 |        3 |        8 |        2 |     84% | 54, 65-66 |
| diytracker/services/accounts.py             |       64 |        4 |       16 |        4 |     90% |90, 96, 102, 142 |
| diytracker/services/acts.py                 |      383 |       14 |      172 |       18 |     94% |229, 418, 425, 435, 455, 533, 534-\>538, 596, 613-\>620, 699, 701, 725, 727, 730, 731-\>734, 752, 775, 785-\>777 |
| diytracker/services/analytics.py            |      180 |       10 |       46 |        2 |     95% |112-113, 172-175, 181-184, 302 |
| diytracker/services/archive.py              |       32 |        2 |        4 |        0 |     94% |     80-81 |
| diytracker/services/audit.py                |        8 |        0 |        2 |        0 |    100% |           |
| diytracker/services/auth.py                 |       33 |        0 |       10 |        0 |    100% |           |
| diytracker/services/auto\_approval.py       |      266 |       15 |      100 |       11 |     92% |169-175, 384, 391-\>395, 412, 437, 495, 583-584, 586-587, 603-\>596, 616, 620, 622-\>625 |
| diytracker/services/bands.py                |      328 |       23 |      156 |       17 |     91% |214, 230, 249, 275, 277, 294, 298-\>290, 302, 312-\>290, 328, 360, 384, 403, 428-\>431, 432, 568-577, 595, 614 |
| diytracker/services/cache.py                |        7 |        0 |        0 |        0 |    100% |           |
| diytracker/services/calendar\_image.py      |      232 |       40 |       92 |       15 |     79% |48-57, 101-\>99, 108-\>107, 110, 122-\>121, 124, 156-158, 175-187, 200-207, 248, 253, 297-298, 315-316, 336, 340-\>348, 342-\>344 |
| diytracker/services/calendars.py            |       17 |        0 |        4 |        1 |     95% | 181-\>183 |
| diytracker/services/cantons.py              |       35 |        2 |       10 |        2 |     91% |    41, 61 |
| diytracker/services/cities.py               |       49 |        0 |       14 |        0 |    100% |           |
| diytracker/services/contact.py              |        6 |        0 |        0 |        0 |    100% |           |
| diytracker/services/data\_cleanup.py        |       50 |        2 |       18 |        4 |     91% |66, 78-\>86, 87, 94-\>68 |
| diytracker/services/db\_stats.py            |       61 |        0 |       12 |        0 |    100% |           |
| diytracker/services/dev\_seed.py            |       53 |        1 |       18 |        1 |     97% |       172 |
| diytracker/services/errors.py               |        1 |        0 |        0 |        0 |    100% |           |
| diytracker/services/event\_dedup.py         |       48 |        2 |       14 |        2 |     94% |53-\>51, 61-\>63, 85-86 |
| diytracker/services/event\_views.py         |       61 |        2 |       18 |        0 |     97% |     65-66 |
| diytracker/services/events.py               |      128 |        3 |       36 |        4 |     96% |40, 65-\>72, 83, 256 |
| diytracker/services/flyer\_extract.py       |      121 |        1 |       18 |        0 |     99% |       281 |
| diytracker/services/genre\_catalog.py       |      277 |        6 |       98 |       10 |     96% |334-\>329, 366-\>360, 540, 557, 587, 589-\>597, 667, 669, 694, 726-\>728 |
| diytracker/services/genres.py               |       45 |        0 |       12 |        2 |     96% |45-\>47, 61-\>47 |
| diytracker/services/help\_tasks.py          |       56 |        0 |       12 |        1 |     99% | 182-\>184 |
| diytracker/services/human\_traffic.py       |      147 |        6 |       46 |        2 |     96% |141-142, 144, 218, 221-222 |
| diytracker/services/i18n.py                 |       43 |        3 |       12 |        1 |     93% | 41, 50-51 |
| diytracker/services/ics.py                  |       90 |        6 |       38 |       13 |     85% |93, 103, 104-\>106, 133, 135-\>137, 143-\>145, 145-\>147, 148-\>150, 151, 154, 175-\>177, 179, 181-\>183 |
| diytracker/services/ingest.py               |       80 |        1 |       28 |        1 |     98% |        96 |
| diytracker/services/ingest\_dedup.py        |       78 |        3 |       32 |        3 |     95% |64, 139, 185-\>181, 276 |
| diytracker/services/limits.py               |        7 |        1 |        0 |        0 |     86% |        15 |
| diytracker/services/mail.py                 |       33 |        0 |        6 |        0 |    100% |           |
| diytracker/services/page\_texts.py          |       13 |        0 |        0 |        0 |    100% |           |
| diytracker/services/page\_views.py          |       66 |        1 |       18 |        1 |     98% |       106 |
| diytracker/services/queue\_approval.py      |      131 |        2 |       38 |        4 |     96% |111-\>114, 224, 236-\>238, 393 |
| diytracker/services/queue\_review.py        |       73 |        2 |       10 |        2 |     95% |  109, 111 |
| diytracker/services/redirects.py            |       16 |        0 |        6 |        0 |    100% |           |
| diytracker/services/scrape\_detection.py    |      156 |       16 |       62 |        9 |     86% |129, 143, 173, 194, 212, 229-232, 243-245, 247, 251, 269-271 |
| diytracker/services/scrape\_events.py       |      540 |       64 |      264 |       68 |     81% |126, 180, 241-\>246, 332, 334-\>352, 340-\>352, 342-\>352, 352-\>328, 358-361, 362-\>431, 400, 406-\>412, 408-\>407, 410-\>407, 415-\>431, 419-\>418, 424-\>431, 440, 445-\>449, 451-\>454, 458-\>493, 479-\>493, 489-490, 496-\>510, 501-\>510, 503-\>510, 512-\>530, 515-\>517, 517-\>519, 519-\>525, 522-\>524, 532-\>543, 535-\>537, 577-\>584, 587-\>592, 589-\>587, 592-\>597, 594-\>597, 599-\>604, 605-\>610, 607-\>605, 610-\>632, 616-\>632, 626-627, 634-\>655, 641, 647-\>649, 652-654, 657-\>662, 670-\>672, 674-\>664, 678-\>682, 684-\>688, 686-\>688, 689-\>693, 695-\>700, 698-\>696, 701-\>707, 708-\>713, 710-\>708, 714-\>718, 747, 778, 787-791, 809-\>811, 825, 827, 830-831, 862-\>865, 881-884, 947-998, 1002 |
| diytracker/services/scraper.py              |      183 |       20 |       36 |        6 |     88% |52, 58-60, 95-96, 254-259, 292, 295-297, 299, 311, 375, 384 |
| diytracker/services/search.py               |       37 |        0 |       10 |        0 |    100% |           |
| diytracker/services/seasonal.py             |        9 |        0 |        2 |        0 |    100% |           |
| diytracker/services/security.py             |       39 |        0 |        6 |        1 |     98% | 133-\>140 |
| diytracker/services/seo.py                  |      170 |        5 |       78 |       15 |     92% |204-\>208, 253, 274, 275-\>277, 277-\>279, 279-\>281, 299, 324-\>327, 331-\>334, 335, 349-\>351, 351-\>353, 353-\>356, 394, 409-\>412 |
| diytracker/services/suspect\_report.py      |      120 |        3 |       28 |        5 |     95% |80, 83, 100, 105-\>97, 173-\>179 |
| diytracker/services/tags.py                 |      121 |        1 |       38 |        2 |     98% |204, 247-\>249 |
| diytracker/services/transaction.py          |       31 |        0 |        4 |        0 |    100% |           |
| diytracker/services/uploads.py              |      125 |        5 |       38 |        3 |     94% |77, 135-137, 176, 237-\>235 |
| diytracker/services/venue.py                |      258 |        1 |      114 |        4 |     99% |75-\>79, 178, 189-\>185, 253-\>226 |
| diytracker/services/venue\_accessibility.py |       53 |        5 |       26 |        4 |     86% |54, 56, 58-59, 63 |
| diytracker/services/venue\_geocode.py       |       46 |        5 |       14 |        2 |     88% |61-74, 81, 85 |
| diytracker/services/venue\_pages.py         |       58 |        1 |       18 |        1 |     97% |       121 |
| diytracker/services/venue\_parsers.py       |     1071 |      344 |      464 |       65 |     66% |78, 112, 131-132, 149-150, 211, 216-217, 220, 231-232, 241-\>238, 308, 314, 355, 358, 399-401, 403, 444-445, 447, 484-485, 487, 526-530, 532, 565-566, 569-571, 592, 596, 600, 641-642, 644, 676, 682-683, 685, 717, 720-721, 724-731, 763, 766, 769-770, 772, 804, 807-808, 810, 815-816, 861, 864, 870-871, 910, 913-914, 916, 954, 964-986, 1019-\>1040, 1057-1087, 1108, 1111-1112, 1153, 1213-1214, 1231-1253, 1269, 1286, 1302-1330, 1359, 1362-1363, 1365, 1376, 1400, 1404-1405, 1407, 1421-\>1409, 1424, 1457-1458, 1460, 1521-1549, 1583-1604, 1616-1630, 1635-1640, 1647-1664, 1702-1705, 1730, 1734, 1780, 1801, 1805, 1882, 1908, 1937-1945, 1953-1973, 1981-2014, 2025-2046, 2058-2063, 2068-2089, 2113-2145, 2149 |
| diytracker/services/venue\_profiles.py      |       82 |        1 |       28 |        1 |     98% |       122 |
| diytracker/services/venue\_sources.py       |       67 |        0 |        0 |        0 |    100% |           |
| diytracker/utils.py                         |      136 |        1 |       62 |        1 |     99% |       556 |
| **TOTAL**                                   | **9661** |  **930** | **3014** |  **371** | **88%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/lucaggett/diytracker/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/lucaggett/diytracker/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/lucaggett/diytracker/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/lucaggett/diytracker/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Flucaggett%2Fdiytracker%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/lucaggett/diytracker/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.