# R14 제조사 데이터시트·카탈로그 PDF (3차 보완)

> 2026-12-02 수집. 공급 제품 DB의 빈 부품번호·기본값을 채우고 AVL에 있지만 DB에 없던 커넥터 제조사를 보충하려고 제조사 공식 사이트에서 받은 PDF다(DEC-23, [docs/15](../../docs/15_AVL_수집경로_조사.md) 13장). PDF는 제조사 저작물이라 git에 올리지 않는다(`.gitignore`). 이 README와 `manifest.csv`만 추적한다. 들인 뒤에는 고치지 않는다.

| 항목 | 내용 |
|---|---|
| 파일 | PDF 178개: Coilcraft 인덕터 데이터시트 73, JST 커넥터 시리즈 카탈로그 15, 연호전자 커넥터 시리즈 사양서 90 |
| 받은 곳 | Coilcraft `coilcraft.com/pdfs/<시리즈>.pdf`(공식 `getmedia` PDF로 넘어감), JST `jst-mfg.com/product/pdf/eng/`(일부 `jst.com`), 연호전자 `yeonho.com/app/product/ca/` |
| 지킨 것 | 접속 주체 `DabomAVLResearch/1.0`, 요청 사이 3초. 봇 확인·403·로그인·약관 동의는 우회하지 않음(Coilcraft 제품 HTML 페이지는 Cloudflare 확인이 떠서 쓰지 않음). 웹 검색은 공식 PDF 주소를 찾는 데만 썼다 |
| 편집 | 없음. 받은 그대로 둔다. 모든 파일이 `%PDF` 헤더로 시작함을 확인했다 |
| 목록 | `manifest.csv`: 도메인·제조사·파일·제목·인쇄 날짜·쪽 수·크기·SHA-256·출처 URL·뽑은 행 수·한계 |

## 폴더 구조

```text
R14_Vendor_Guides_Supplement/
├─ Inductor/Coilcraft/<시리즈>.pdf
├─ Connector/JST/J_e<시리즈>.pdf
├─ Connector/Yeonho/Y_<시리즈>.pdf
├─ manifest.csv
└─ README.md
```

공급 제품 DB(목업 `DATA.avl`)에서는 이 폴더의 문서를 `R14/<도메인>/<제조사>/<파일>` 키로 가리킨다.
