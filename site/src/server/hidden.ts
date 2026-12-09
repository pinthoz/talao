// Which readings the lists leave out (readings.hidden): the same invoice read twice
// (the same photo again, or another photo of it) is one invoice. Among the
// readings of one photo (photo_key), the one corrected by hand is kept, else the
// first read (then the smallest id); among those kept, the same again per invoice
// (doc_key). The others stay, so a link to one still opens and "apagar repetidas"
// can remove them. Same rules as _keys in app/store.py.
//
// store.ts runs this for one account ($1 = user id) after every save or delete,
// inside the same transaction; scripts/migrate.mts runs it for every account to
// fill the column. No imports and no path aliases: migrate.mts loads this file
// directly with Node.

/** An UPDATE that sets `hidden` on the readings of one account, or of all. */
export function hiddenSql(oneUser: boolean): string {
  const only = (column: string) => (oneUser ? `WHERE ${column} = $1` : "");
  return `
  WITH by_photo AS (
    SELECT user_id, id, read_at, edited, doc_key,
           ROW_NUMBER() OVER (PARTITION BY user_id, COALESCE(photo_key, id) ORDER BY edited DESC, read_at, id) AS rn
      FROM readings ${only("user_id")}),
  kept AS (
    SELECT user_id, id FROM (
      SELECT user_id, id,
             ROW_NUMBER() OVER (PARTITION BY user_id, COALESCE(doc_key, id) ORDER BY edited DESC, read_at, id) AS rn
        FROM by_photo WHERE rn = 1) b
     WHERE rn = 1),
  wanted AS (
    SELECT r.user_id, r.id, (k.id IS NULL) AS hidden
      FROM readings r LEFT JOIN kept k ON k.user_id = r.user_id AND k.id = r.id
     ${only("r.user_id")})
  UPDATE readings SET hidden = wanted.hidden
    FROM wanted
   WHERE readings.user_id = wanted.user_id AND readings.id = wanted.id
     AND readings.hidden IS DISTINCT FROM wanted.hidden`;
}
