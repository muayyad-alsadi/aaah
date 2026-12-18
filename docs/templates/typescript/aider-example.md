<<< @b
src/app.ts:20-45
<<<<<<< SEARCH
export function load(path: string) {
...body
  return err;
=======
export function load(path: string) {
...body
  return new Error(`load failed: ${err}`);
>>>>>>> REPLACE
>>> @b
