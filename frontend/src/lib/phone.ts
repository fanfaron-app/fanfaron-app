import examples from 'libphonenumber-js/examples.mobile.json';
import {
    type CountryCode,
    type Examples,
    getExampleNumber,
    parsePhoneNumberFromString,
} from 'libphonenumber-js/mobile';

/** Format an E.164 phone number for display in its national convention
 *  (e.g. "06 12 34 56 78"). */
export function formatPhone(phone: string): string {
    const parsed = parsePhoneNumberFromString(phone);
    return parsed ? parsed.formatNational() : phone;
}

/** Format a login identifier for display: emails are shown unchanged, phone
 *  numbers in their national convention. The stored identifier is the raw login
 *  input, so a bare national number needs a default region to parse; falls back
 *  to the raw value when parsing fails. */
export function formatIdentifier(identifier: string, region?: string): string {
    if (identifier.includes('@')) return identifier;
    const parsed = parsePhoneNumberFromString(
        identifier,
        region ? (region as CountryCode) : undefined,
    );
    return parsed?.formatNational() ?? identifier;
}

/** A prettified, national example mobile number for a region, used as an
 *  input placeholder (e.g. "FR" -> "06 12 34 56 78"). Empty for unknown regions. */
export function examplePhone(region: string): string {
    const example = getExampleNumber(
        region as CountryCode,
        examples as Examples,
    );
    return example ? example.formatNational() : '';
}

/** Whether a phone number typed by a person is a real number, read in the
 *  region's national convention when it has no country code. */
export function isValidPhone(input: string, region: string): boolean {
    return (
        parsePhoneNumberFromString(input, region as CountryCode)?.isValid() ??
        false
    );
}
