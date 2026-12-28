// 시장 인텔리전스: 국가 선택, 카드 넘기기, 분석 결과 탭. 내용은 모두 Django가 그려 두고 여기서는 보이기만 바꾼다.
(() => {
  const all = (selector, root = document) => [...root.querySelectorAll(selector)];
  const dash = document.querySelector('.dash');
  // 시장 자료를 못 받으면 Django가 안내만 그린다.
  if (!dash) return;

  const selects = all('[data-country-select]');
  function pickCountry(code) {
    for (const select of selects) {
      const fallback = select.closest('[data-default]')?.dataset.default ?? '';
      select.value = code || fallback;
      select.previousElementSibling.src = select.selectedOptions[0].dataset.flag;
    }
    for (const button of all('[data-pick]', dash)) {
      button.setAttribute('aria-pressed', button.dataset.pick === code);
    }
    for (const panel of all('[data-for]', dash)) {
      const fallback = panel.closest('[data-default]')?.dataset.default ?? '';
      panel.hidden = panel.dataset.for !== (code || fallback);
    }
    for (const name of all('[data-country-name]', dash)) {
      const select = name.closest('.dash-card').querySelector('select');
      name.textContent = select.selectedOptions[0].text;
    }
  }
  for (const select of selects) select.addEventListener('change', () => pickCountry(select.value));
  for (const button of all('[data-pick]', dash)) {
    button.addEventListener('click', () => pickCountry(button.dataset.pick));
    if (button.tagName !== 'BUTTON') {
      button.addEventListener('keydown', (event) => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        pickCountry(button.dataset.pick);
      });
    }
  }
  pickCountry(dash.dataset.country);

  const [previous, next] = all('[data-step]', dash);
  function openCard(card) {
    const rail = card.parentElement;
    const cards = all('[data-card]', rail);
    const index = cards.indexOf(card);
    for (const item of all('[data-card]', dash)) {
      item.setAttribute('aria-current', item === card);
      dash.querySelector(`#card-${item.dataset.card}`).hidden = item !== card;
    }
    for (const item of all('[data-group]', dash)) item.hidden = item.dataset.group !== rail.dataset.group;
    for (const tab of all('[data-mode]', dash)) {
      tab.setAttribute('aria-selected', tab.dataset.mode === rail.dataset.group);
    }
    dash.querySelector('[data-page]').textContent = `${index + 1} / ${cards.length}`;
    previous.disabled = index === 0;
    next.disabled = index === cards.length - 1;
    previous.onclick = () => openCard(cards[index - 1]);
    next.onclick = () => openCard(cards[index + 1]);
  }
  for (const card of all('[data-card]', dash)) card.addEventListener('click', () => openCard(card));
  for (const tab of all('[data-mode]', dash)) {
    tab.addEventListener('click', () =>
      openCard(dash.querySelector(`.dash-rail[data-group="${tab.dataset.mode}"] [data-card]`)),
    );
  }
  openCard(dash.querySelector('[data-card]'));

  const result = document.querySelector('.result');
  if (!result) return;
  const tabs = all('.result-tabs button', result);
  const slides = all('.result-slides .window', result);
  let current = 0;
  function openSlide(index) {
    current = (index + slides.length) % slides.length;
    slides.forEach((slide, i) => (slide.hidden = i !== current));
    tabs.forEach((tab, i) => tab.setAttribute('aria-selected', i === current));
  }
  tabs.forEach((tab, i) => tab.addEventListener('click', () => openSlide(i)));
  result.querySelector('.prev').addEventListener('click', () => openSlide(current - 1));
  result.querySelector('.next').addEventListener('click', () => openSlide(current + 1));
})();
