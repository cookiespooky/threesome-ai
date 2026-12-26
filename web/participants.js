'use strict';

// Each row has a stable identity independent of its provider and display name.
function editPeople() {
  const members = $('members');
  members.replaceChildren();
  $('peopleError').textContent = '';
  for (const person of settings().participants) memberRow(person);
  $('people').showModal();
}
function memberRow(person) {
  const row = el('div', 'member');
  const field = (title, tag = 'select') => {
    const label = el('label', '', title), input = el(tag);
    label.append(input);
    row.append(label);
    return input;
  };
  const name = field('Name', 'input'), source = field('Provider'), model = field('Model'), effort = field('Thinking');
  const remove = el('button', 'icon');
  name.required = true;
  name.maxLength = 48;
  name.value = person.name;
  const providerName = id => ({claude: 'Claude Code', gpt: 'Codex'})[id] || id;
  for (const key of Object.keys(S.accounts)) source.add(new Option(providerName(key), key));
  if (!S.accounts[person.provider]) source.add(new Option(person.provider + ' (missing)', person.provider));
  source.value = person.provider;
  const efforts = preferred => {
    const account = S.accounts[source.value];
    const current = account?.models.find(m => m.id === (model.value || account.default));
    const options = current?.efforts || [];
    effort.replaceChildren();
    if (account?.textOnly) effort.add(new Option('—', ''));
    else if (options.length) {
      for (const key of options) effort.add(new Option(EFFORTS[key] || key, key));
      if (options.includes(preferred)) effort.value = preferred;
      else if (options.includes('medium')) effort.value = 'medium';
    } else effort.add(new Option(EFFORTS[preferred] || 'Default', preferred));
    effort.disabled = effort.options.length < 2;
  };
  const models = (selected, thinking) => {
    const account = S.accounts[source.value];
    model.replaceChildren();
    if (!account?.textOnly) model.add(new Option('Default', ''));
    for (const m of account?.models || []) model.add(new Option(m.name, m.id));
    if (selected && !account?.models.some(m => m.id === selected)) model.add(new Option(selected, selected));
    if (selected) model.value = selected;
    model.title = account?.error || model.value;
    efforts(thinking);
  };
  source.onchange = () => {
    if (name.value === person.name) name.value = uniqueName(NAMES[source.value] || source.value, name);
    models('', 'medium');
  };
  model.onchange = () => efforts(effort.value);
  models(person.model, person.effort);
  remove.type = 'button';
  remove.ariaLabel = 'Remove participant';
  remove.append(icon(CROSS));
  remove.onclick = () => row.remove();
  row.append(remove);
  const newId = 'm' + crypto.randomUUID();
  row.read = () => ({
    id: source.value === person.provider ? person.id || newId : newId,
    name: name.value.trim(), provider: source.value, model: model.value, effort: effort.value
  });
  $('members').append(row);
}
function uniqueName(base, except) {
  const used = [...$('members').querySelectorAll('input')].filter(i => i !== except).map(i => i.value.toLowerCase());
  let name = base, n = 2;
  while (used.includes(name.toLowerCase())) name = base + ' ' + n++;
  return name;
}
$('addMember').onclick = () => {
  memberRow({name: uniqueName('Claude'), provider: 'claude', model: '', effort: 'medium'});
  $('members').lastChild.querySelector('input').select();
};
$('cancelPeople').onclick = () => $('people').close();
$('roster').onsubmit = async e => {
  e.preventDefault();
  const participants = [...$('members').children].map(row => row.read());
  $('savePeople').disabled = true;
  if (await configure({participants})) $('people').close();
  $('savePeople').disabled = false;
};
