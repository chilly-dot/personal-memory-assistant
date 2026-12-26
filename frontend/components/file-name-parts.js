export function splitName(name) {
  const pos=name.lastIndexOf('.');
  return pos>0 && pos<name.length-1
    ? {stem:name.slice(0,pos),suffix:name.slice(pos)}
    : {stem:name,suffix:''};
}

export function withSuffix(input,original) {
  const {suffix}=splitName(original);
  let stem=input.trim();
  if(suffix && stem.toLowerCase().endsWith(suffix.toLowerCase()))stem=stem.slice(0,-suffix.length).trim();
  return stem ? stem+suffix : '';
}
