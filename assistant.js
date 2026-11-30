const form = document.querySelector('#assistant-chat-form');
const log = document.querySelector('#assistant-log');
const status = document.querySelector('#assistant-status');
const history = [];

function addMessage(label, parts) {
  const message = document.createElement('li');
  const heading = document.createElement('strong');
  let number = 0;
  heading.textContent = label;
  message.append(heading);
  for (const { text, citations = [] } of parts) {
    const paragraph = document.createElement('p');
    const chars = Array.from(text);
    let position = 0;
    for (const source of citations) {
      paragraph.append(chars.slice(position, source.end).join(''));
      const link = document.createElement('a');
      link.href = source.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.textContent = ` [${++number}]`;
      link.setAttribute('aria-label', source.title);
      paragraph.append(link);
      position = source.end;
    }
    paragraph.append(chars.slice(position).join(''));
    message.append(paragraph);
  }
  log.append(message);
  message.scrollIntoView({ block: 'nearest' });
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  const input = form.elements.question;
  const button = form.querySelector('button');
  const question = input.value.trim();
  if (!question || button.disabled) return;

  const body = new URLSearchParams(new FormData(form));
  const recent = history.slice(-6);
  body.set('question', question);
  body.set('history', JSON.stringify(recent));
  while (body.toString().length > 15000 && recent.length) {
    recent.splice(0, 2);
    body.set('history', JSON.stringify(recent));
  }

  button.disabled = true;
  input.readOnly = true;
  status.textContent = 'Đang xử lý câu hỏi…';
  try {
    const response = await fetch(form.action, { method: 'POST', body });
    const result = await response.json();
    if (!response.ok) {
      status.textContent = result.error || 'Chưa gửi được câu hỏi. Vui lòng thử lại.';
      return;
    }
    addMessage('Bạn', [{ text: question }]);
    addMessage('Trợ lý', result.parts);
    history.push(question, Array.from(result.parts.map(part => part.text).join('\n')).slice(0, 2400).join(''));
    if (history.length > 6) history.splice(0, 2);
    input.value = '';
    status.textContent = '';
  } catch {
    status.textContent = 'Chưa nhận được phản hồi. Vui lòng thử lại.';
  } finally {
    button.disabled = false;
    input.readOnly = false;
    input.focus({ preventScroll: true });
  }
});
