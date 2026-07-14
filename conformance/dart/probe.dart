import 'dart:convert';
import 'dart:io';

import 'package:hex/hex.dart';
import 'package:znn_sdk_dart/src/abi/abi_types.dart';
import 'package:znn_sdk_dart/src/crypto/crypto.dart';
import 'package:znn_sdk_dart/znn_sdk_dart.dart';

dynamic errorOf(void Function() operation) {
  try {
    operation();
    return null;
  } catch (error) {
    return error.toString();
  }
}

Future<dynamic> asyncErrorOf(Future<void> Function() operation) async {
  try {
    await operation();
    return null;
  } catch (error) {
    return error.toString();
  }
}

Map<String, dynamic> abiTypeSupport() {
  final names = <String>[
    'address',
    'bool',
    'string',
    'bytes',
    'hash',
    'tokenStandard',
    'uint8',
    'uint256',
    'int8',
    'int256',
    'uint8[]',
    'uint8[2]',
    '(uint256,string)',
    'tuple(uint256,string)',
    for (var size = 1; size <= 32; size++) 'bytes$size',
  ];
  return {for (final name in names) name: errorOf(() => AbiType.getType(name))};
}

Map<String, dynamic> abiIntegerBounds() {
  final values = <String, (String, BigInt)>{
    'uint8.max': ('uint8', BigInt.from(255)),
    'uint8.overflow': ('uint8', BigInt.from(256)),
    'uint8.negative': ('uint8', BigInt.from(-1)),
    'int8.max': ('int8', BigInt.from(127)),
    'int8.min': ('int8', BigInt.from(-128)),
    'int8.overflow': ('int8', BigInt.from(128)),
    'int8.underflow': ('int8', BigInt.from(-129)),
    'uint256.overflow': ('uint256', BigInt.one << 256),
    'int256.overflow': ('int256', BigInt.one << 255),
    'int256.underflow': ('int256', -(BigInt.one << 255) - BigInt.one),
  };
  return {
    for (final entry in values.entries)
      entry.key: errorOf(
        () => AbiType.getType(entry.value.$1).encode(entry.value.$2),
      ),
  };
}

Map<String, dynamic> abiFixedBytesValidation() {
  return {
    for (final size in [1, 4, 31, 32])
      'bytes$size': {
        'exactLengthError': errorOf(
          () => AbiType.getType('bytes$size').encode(List<int>.filled(size, 1)),
        ),
        'shortLengthError': errorOf(
          () => AbiType.getType(
            'bytes$size',
          ).encode(List<int>.filled(size - 1, 1)),
        ),
        'longLengthError': errorOf(
          () => AbiType.getType(
            'bytes$size',
          ).encode(List<int>.filled(size + 1, 1)),
        ),
      },
  };
}

Map<String, dynamic> abiArityAndDecode() {
  final abi = Abi.fromJson(
    '[{"type":"function","name":"Two","inputs":['
    '{"name":"a","type":"uint8"},{"name":"b","type":"uint8"}]}]',
  );
  final signed = AbiType.getType('int8');
  final encodedMinusOne = signed.encode(BigInt.from(-1));
  return {
    'tooFewArgumentsError': errorOf(() => abi.encodeFunction('Two', [1])),
    'tooManyArgumentsError': errorOf(
      () => abi.encodeFunction('Two', [1, 2, 3]),
    ),
    'int8MinusOneDecoded': signed.decode(encodedMinusOne).toString(),
    'boolTwoDecoded': AbiType.getType(
      'bool',
    ).decode(List<int>.filled(31, 0) + [2]),
  };
}

bool verifyPow(Hash hash, int difficulty, String nonceHex) {
  final nonce = HEX.decode(nonceHex);
  final digest = Crypto.digest([...nonce, ...hash.getBytes()!]);
  var comparison = BigInt.zero;
  for (var index = 7; index >= 0; index--) {
    comparison = (comparison << 8) | BigInt.from(digest[index]);
  }
  final space = BigInt.one << 64;
  final target = space - (space ~/ BigInt.from(difficulty));
  return comparison >= target;
}

Future<Map<String, dynamic>> powProbe() async {
  final hash = Hash.parse(List.filled(32, '22').join());
  final result = <String, dynamic>{};
  for (final difficulty in [1, 2, 10]) {
    try {
      final nonce = await generatePoW(hash, difficulty);
      result['difficulty-$difficulty'] = {
        'nonce': nonce,
        'hexLength': RegExp(r'^[0-9a-f]{16}$').hasMatch(nonce),
        'valid': RegExp(r'^[0-9a-f]{16}$').hasMatch(nonce)
            ? verifyPow(hash, difficulty, nonce)
            : false,
      };
    } catch (error) {
      result['difficulty-$difficulty'] = {'error': error.toString()};
    }
  }
  return result;
}

Future<Map<String, dynamic>> keyfileProbe() async {
  final entropy = List<int>.filled(32, 0);
  final encrypted = await EncryptedFile.encrypt(
    entropy,
    'password',
    metadata: {
      'baseAddress': emptyAddress.toString(),
      'walletType': 'keystore',
    },
  );
  final jsonObject = encrypted.toJson();
  final argon = jsonObject['crypto']['argon2Params'] as Map<String, dynamic>;
  final directory = await Directory.systemTemp.createTemp('znn-dart-keyfile-');
  final path = File('${directory.path}/tampered.json');
  await path.writeAsString(jsonEncode(jsonObject));
  final manager = KeyStoreManager(walletPath: directory);
  final tamperError = await asyncErrorOf(() async {
    await manager.readKeyStore('password', path);
  });
  await directory.delete(recursive: true);
  return {
    'argon2ParamKeys': argon.keys.toList()..sort(),
    'plaintextBytes': (await encrypted.decrypt('password')).length,
    'tamperedBaseAddressError': tamperError,
    'upgradeStatusApiExposed': false,
  };
}

Map<String, dynamic> modelProbe() {
  final zeroHash = emptyHash.toString();
  final zeroAddress = emptyAddress.toString();
  final vote = {'id': zeroHash, 'yes': 1, 'no': 2, 'total': 3};
  final phaseWire = {
    'phase': {
      'id': zeroHash,
      'projectID': zeroHash,
      'name': 'phase',
      'description': 'description',
      'url': 'sample.com',
      'znnFundsNeeded': '1',
      'qsrFundsNeeded': '2',
      'creationTimestamp': 3,
      'acceptedTimestamp': 4,
      'status': 1,
    },
    'votes': vote,
  };
  final projectWire = {
    'id': zeroHash,
    'owner': zeroAddress,
    'name': 'project',
    'description': 'description',
    'url': 'sample.com',
    'znnFundsNeeded': '1',
    'qsrFundsNeeded': '2',
    'creationTimestamp': 3,
    'lastUpdateTimestamp': 4,
    'status': 1,
    'phaseIds': [zeroHash],
    'votes': vote,
    'phases': [phaseWire],
  };
  final momentum = Momentum.fromJson({
    'version': 1,
    'chainIdentifier': 1,
    'hash': zeroHash,
    'previousHash': zeroHash,
    'height': 1,
    'timestamp': 1,
    'data': base64Encode([1, 2, 3]),
    'content': [
      {'address': zeroAddress, 'hash': zeroHash, 'height': 1},
    ],
    'changesHash': zeroHash,
    'publicKey': base64Encode([1]),
    'signature': base64Encode([2]),
    'producer': zeroAddress,
  });
  return {
    'timeChallengeJsonKeys': (TimeChallengeInfo(
      methodName: 'Update',
      paramsHash: emptyHash,
      challengeStartHeight: 1,
    ).toJson().keys.toList()..sort()),
    'fusionEntryJsonKeys': (FusionEntry(
      beneficiary: emptyAddress,
      expirationHeight: 1,
      id: emptyHash,
      qsrAmount: BigInt.one,
    ).toJson().keys.toList()..sort()),
    'getRequiredParamNumericBlockTypeError': errorOf(
      () => GetRequiredParam.fromJson({
        'address': zeroAddress,
        'blockType': 2,
        'toAddress': zeroAddress,
        'data': base64Encode([1]),
      }),
    ),
    'getRequiredParamOptionalFieldsError': errorOf(
      () => GetRequiredParam.fromJson({
        'address': zeroAddress,
        'blockType': '2',
        'toAddress': null,
        'data': null,
      }),
    ),
    'getRequiredParamNullDataToJsonError': errorOf(
      () => GetRequiredParam(
        address: emptyAddress,
        blockType: 2,
        toAddress: emptyAddress,
        data: null,
      ).toJson(),
    ),
    'momentumContentToJsonRuntimeTypes': (momentum.toJson()['content'] as List)
        .map((item) => item.runtimeType.toString())
        .toList(),
    'phaseToJson': Phase.fromJson(phaseWire).toJson(),
    'projectToJson': Project.fromJson(projectWire).toJson(),
  };
}

Map<String, dynamic> enumProbe() => {
  'AcceleratorProjectStatus': {
    for (final value in AcceleratorProjectStatus.values)
      value.name: value.index,
  },
  'AcceleratorProjectVote': {
    for (final value in AcceleratorProjectVote.values) value.name: value.index,
  },
  'BlockTypeEnum': {
    for (final value in BlockTypeEnum.values) value.name: value.index,
  },
  'SyncState': {for (final value in SyncState.values) value.name: value.index},
};

Map<String, dynamic> primitiveValidationProbe() {
  final wrongPrefix = Address('x', List<int>.filled(20, 0)).toString();
  return {
    'addressWrongPrefix': wrongPrefix,
    'addressWrongPrefixParseError': errorOf(() => Address.parse(wrongPrefix)),
    'addressShortCoreConstructionError': errorOf(
      () => Address('z', List<int>.filled(19, 0)),
    ),
    'hashShortConstructionError': errorOf(
      () => Hash.fromBytes(List<int>.filled(31, 0)),
    ),
    'tokenStandardShortConstructionError': errorOf(
      () => TokenStandard.fromBytes(List<int>.filled(9, 0)),
    ),
    'hashHeightNegativeError': errorOf(
      () => HashHeight(emptyHash, -1).getBytes(),
    ),
    'hashHeightOverflowError': errorOf(
      () => HashHeight(emptyHash, 1 << 64).getBytes(),
    ),
  };
}

Future<void> main() async {
  final report = {
    'abiTypeSupport': abiTypeSupport(),
    'abiIntegerBounds': abiIntegerBounds(),
    'abiFixedBytesValidation': abiFixedBytesValidation(),
    'abiArityAndDecode': abiArityAndDecode(),
    'enumValues': enumProbe(),
    'primitiveValidation': primitiveValidationProbe(),
    'keyfile': await keyfileProbe(),
    'models': modelProbe(),
    'proofOfWork': await powProbe(),
  };
  const encoder = JsonEncoder.withIndent('  ');
  stdout.writeln(encoder.convert(report));
}
