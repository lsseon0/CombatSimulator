# 마영전 KR DB 이전 규칙

| 판 | 파일 | 적용 | 되돌리기 |
|---|---|---|---|
| 46.1 | `../schema.sql` | `db.install(conn)` (CREATE TABLE IF NOT EXISTS, 여러 번 실행해도 같음) | 공식 시드 판: `db.rollback_revision(conn, rev_id)` / 전체: `db.rebuild(path)` |
| 46.2 | `../schema.sql` (`item_links`·`table_facts` 추가) | 같은 `db.install(conn)`: 기존 DB에 새 표만 생긴다. 새 표에 행을 넣으려면 새 판을 적재 | 새 표만 쓰는 판: `db.rollback_revision` / 전체: `db.rebuild(path)` |

- 데이터 변경은 스키마 이전이 아니라 **새 판(data_revisions)** 으로 넣는다. 같은 시드 해시는 판을 늘리지 않는다.
- 적재 중 한 행이라도 실패하면 판 전체를 ROLLBACK 한다(이전 판·실험 기록 유지).
- 시나리오가 참조하는 판은 되돌리지 않는다(실험 재현 보존).
- 생성된 `.sqlite` 파일은 커밋하지 않는다(`webdata/` 아래 또는 임시 폴더).
