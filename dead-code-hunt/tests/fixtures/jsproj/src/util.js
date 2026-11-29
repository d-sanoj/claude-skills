export function findChrome() {
  return '/usr/bin/google-chrome';
}

export async function launchChrome() {
  const path = findChrome();
  return path;
}

export function deadHelper() {
  return 0;
}
