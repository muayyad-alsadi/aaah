<<< @b
src/app.ts
<<<<<<< SEARCH
export function load(path: string) {
...body
  return err;
=======
export function load(path: string) {
...body
  return new Error(`load failed: ${err}`);
>>>>>>> REPLACE

src/util.ts:80-110
<<<<<<< SEARCH
  return null;
=======
  return err;
>>>>>>> REPLACE
>>> @b
