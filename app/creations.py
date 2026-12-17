"""A read-only gallery over existing local assistant outputs, including older branches."""
import json
from pathlib import Path
import features as f


def list_items(c, d):
    limit, offset = d.get('limit', 30), d.get('offset', 0)
    if type(offset) != int or type(limit) != int or not (0 <= offset < 2**31 and 1 <= limit <= 60):
        raise ValueError('Choose a valid gallery page.')
    rows = c.execute("""SELECT a.id,a.chat_id AS chat,a.message_id,a.name,a.path,a.mime,a.size,
                       a.source,m.created,substr(u.content,1,16000) AS prompt,t.data AS trace
        FROM attachments a
        JOIN messages m ON m.id=a.message_id AND m.chat_id=a.chat_id
        JOIN messages u ON u.id=m.parent_id AND u.chat_id=m.chat_id
        LEFT JOIN traces t ON t.mid=m.id
        WHERE a.source='local' AND m.source='local' AND m.role='assistant' AND u.role='user'
          AND NOT (a.name LIKE 'Photo.%' AND (a.path LIKE '%/uploads/Photo-%' OR
                   CASE WHEN json_valid(t.data) THEN COALESCE(json_extract(t.data,'$.photoLookup'),0) ELSE 0 END=1))
          AND NOT EXISTS (
              SELECT 1 FROM json_each(CASE WHEN json_valid(t.data) THEN t.data END,'$.checkpoints') cp
              WHERE json_extract(cp.value,'$.id')=a.id AND json_extract(cp.value,'$.reused')=1)
          AND a.mime IN ('image/png','image/jpeg','image/webp','video/mp4')
        ORDER BY m.created DESC, a.id LIMIT ? OFFSET ?""", (limit+1, offset)).fetchall()
    items = []
    for row in rows[:limit]:
        entry = dict(row)
        path = entry.pop('path')
        entry['available'] = False
        if path:
            p = Path(path)
            entry['available'] = (not p.is_symlink() and p.is_file()
                                  and p.resolve().parent == f.GENERATED.resolve())
        try:
            trace = json.loads(entry.pop('trace') or '{}')
        except (TypeError, ValueError):
            trace = {}
        if isinstance(trace, dict):
            for key in ('videoShape', 'pictureShape'):
                if trace.get(key) in ('square','portrait','landscape','auto'):
                    entry[key] = trace[key]
        items.append(entry)
    return {'items':items, 'more':len(rows)>limit}
