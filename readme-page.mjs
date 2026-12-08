export function readmePageText(readmeText) {
  if (readmeText == null) {
    return 'README.md not found';
  }

  if (readmeText === '') {
    return 'README.md is empty';
  }

  return readmeText;
}
