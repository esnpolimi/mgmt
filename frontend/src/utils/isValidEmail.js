export function isValidEmail(email) {
    if (typeof email !== 'string' || /\s/.test(email)) return false;
    const at = email.indexOf('@');
    if (at <= 0 || at !== email.lastIndexOf('@')) return false;
    const dot = email.indexOf('.', at + 2);
    return dot !== -1 && dot < email.length - 1;
}
