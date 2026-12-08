import {readmePageText} from '../readme-page.mjs';

const readmeNode = document.getElementById('readme');

try {
  const response = await fetch('/README.md');
  if (response.status === 404) {
    readmeNode.textContent = readmePageText(null);
  } else {
    const text = await response.text();
    readmeNode.textContent = readmePageText(text);
  }
} catch {
  readmeNode.textContent = readmePageText(null);
}
