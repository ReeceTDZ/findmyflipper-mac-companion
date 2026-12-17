#import <Foundation/Foundation.h>

@interface NSObject (AppleDeviceAuthentication)
+ (NSDictionary *)retrieveOTPHeadersForDSID:(NSString *)dsid;
+ (instancetype)currentDevice;
- (NSString *)uniqueDeviceIdentifier;
- (NSString *)serialNumber;
- (NSString *)serverFriendlyDescription;
@end

int main(void) {
    @autoreleasepool {
        NSBundle *aosKit = [NSBundle bundleWithPath:@"/System/Library/PrivateFrameworks/AOSKit.framework"];
        NSBundle *authKit = [NSBundle bundleWithPath:@"/System/Library/PrivateFrameworks/AuthKit.framework"];
        if (![aosKit load] || ![authKit load]) return 1;

        Class utilities = NSClassFromString(@"AOSUtilities");
        Class deviceClass = NSClassFromString(@"AKDevice");
        if (![utilities respondsToSelector:@selector(retrieveOTPHeadersForDSID:)] ||
            ![deviceClass respondsToSelector:@selector(currentDevice)]) return 1;

        NSDictionary *otp = [utilities retrieveOTPHeadersForDSID:@"-2"];
        id device = [deviceClass currentDevice];
        NSString *machine = otp[@"X-Apple-MD-M"];
        NSString *code = otp[@"X-Apple-MD"];
        NSString *deviceID = [device uniqueDeviceIdentifier];
        NSString *serial = [device serialNumber];
        NSString *description = [device serverFriendlyDescription];
        NSRange application = [description rangeOfString:@"> <" options:NSBackwardsSearch];
        if (!machine.length || !code.length || !deviceID.length || !serial.length ||
            !description.length || application.location == NSNotFound) return 2;

        NSISO8601DateFormatter *dateFormatter = [[NSISO8601DateFormatter alloc] init];
        NSString *platform = [description substringToIndex:application.location + 1];
        // GrandSlam expects the legacy OS spelling in the client-info wire format.
        platform = [platform stringByReplacingOccurrencesOfString:@"<macOS;" withString:@"<Mac OS X;"];
        NSString *localUser = [[deviceID dataUsingEncoding:NSUTF8StringEncoding] base64EncodedStringWithOptions:0];
        NSDictionary *result = @{
            @"X-Apple-I-MD": code,
            @"X-Apple-I-MD-M": machine,
            @"X-Apple-I-MD-RINFO": @"17106176",
            @"X-Apple-I-MD-LU": localUser,
            @"X-Mme-Device-Id": deviceID,
            @"X-Apple-I-SRL-NO": serial,
            @"X-Apple-I-Client-Time": [dateFormatter stringFromDate:[NSDate date]],
            @"X-Apple-I-TimeZone": [NSTimeZone localTimeZone].name,
            @"X-Apple-Locale": [NSLocale currentLocale].localeIdentifier,
            @"loc": [NSLocale currentLocale].localeIdentifier,
            @"X-Mme-Client-Info": [platform stringByAppendingString:@" <com.apple.AuthKit/1 (com.apple.akd/1.0)>"],
        };
        NSData *json = [NSJSONSerialization dataWithJSONObject:result options:0 error:NULL];
        if (!json.length) return 2;
        return fwrite(json.bytes, 1, json.length, stdout) == json.length ? 0 : 2;
    }
}
