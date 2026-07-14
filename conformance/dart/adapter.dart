import 'dart:convert';
import 'dart:io';

import 'package:hex/hex.dart';
import 'package:znn_sdk_dart/src/abi/abi_types.dart';
import 'package:znn_sdk_dart/znn_sdk_dart.dart';

Future<void> main(List<String> arguments) async {
  if (arguments.length != 1) {
    stderr.writeln('usage: dart adapter.dart /path/to/conformance/vectors');
    exitCode = 2;
    return;
  }
  final files =
      Directory(arguments.single)
          .listSync()
          .whereType<File>()
          .where((file) => file.path.endsWith('.json'))
          .toList()
        ..sort((a, b) => a.path.compareTo(b.path));
  final results = <Map<String, dynamic>>[];
  for (final file in files) {
    final document =
        jsonDecode(file.readAsStringSync()) as Map<String, dynamic>;
    for (final raw in document['cases'] as List) {
      final test = raw as Map<String, dynamic>;
      try {
        results.add({'id': test['id'], 'actual': await dispatch(test)});
      } catch (error) {
        results.add({'id': test['id'], 'error': error.toString()});
      }
    }
  }
  const encoder = JsonEncoder.withIndent('  ');
  stdout.writeln(
    encoder.convert({
      'format': 'znn-sdk-results/1',
      'implementation': {
        'name': 'zenon-network/znn_sdk_dart',
        'version': 'v1.0.0',
        'language': 'Dart',
        'commit': 'b21f0f866f4a0d5ae15d86c76b7ae414ca0b973a',
      },
      'complete': true,
      'results': results,
    }),
  );
}

Future<dynamic> dispatch(Map<String, dynamic> test) async {
  final input = test['input'] as Map<String, dynamic>;
  switch (test['operation']) {
    case 'hash.sha3-256':
      final data = input.containsKey('utf8')
          ? utf8.encode(input['utf8'] as String)
          : HEX.decode(input['hex'] as String);
      return HEX.encode(Crypto.digest(data));
    case 'address.from-core':
      return Address('z', HEX.decode(input['coreHex'] as String)).toString();
    case 'address.from-public-key':
      return Address.fromPublicKey(
        HEX.decode(input['publicKeyHex'] as String),
      ).toString();
    case 'token-standard.from-core':
      return TokenStandard.fromBytes(
        HEX.decode(input['coreHex'] as String),
      ).toString();
    case 'hash-height.to-bytes':
      return HEX.encode(
        HashHeight(
          Hash.parse(input['hash'] as String),
          int.parse(input['height'] as String),
        ).getBytes(),
      );
    case 'amount.to-base-units':
      return AmountUtils.extractDecimals(
        input['amount'] as String,
        input['decimals'] as int,
      ).toString();
    case 'amount.from-base-units':
      return AmountUtils.addDecimals(
        BigInt.parse(input['amount'] as String),
        input['decimals'] as int,
      );
    case 'wallet.from-private-key':
      final pair = KeyPair(HEX.decode(input['privateKeyHex'] as String));
      return {
        'publicKeyHex': HEX.encode(await pair.getPublicKey()),
        'address': (await pair.getAddress()).toString(),
      };
    case 'wallet.from-entropy':
      final store = KeyStore.fromEntropy(input['entropyHex'] as String);
      final addresses = <String>[];
      for (final index in input['indices'] as List) {
        addresses.add(
          (await store.getKeyPair(index as int).getAddress()).toString(),
        );
      }
      return {'mnemonic': store.mnemonic, 'addresses': addresses};
    case 'keyfile.decrypt':
      final encrypted = EncryptedFile.fromJson(
        Map<String, dynamic>.from(input['keyFile'] as Map),
      );
      final entropy = await encrypted.decrypt(input['password'] as String);
      return {
        'entropyHex': HEX.encode(entropy),
        'baseAddress': encrypted.metadata?['baseAddress'],
        'needsUpgrade': true,
      };
    case 'abi.selector':
      return HEX.encode(
        Crypto.digest(utf8.encode(input['signature'] as String)).sublist(0, 4),
      );
    case 'abi.encode':
      return '0x${HEX.encode(encodeArguments((input['types'] as List).cast<String>(), input['values'] as List))}';
    case 'abi.reject':
      try {
        encodeArguments(
          (input['types'] as List).cast<String>(),
          input['values'] as List,
        );
        return false;
      } catch (_) {
        return true;
      }
    case 'abi.decode':
      final decoded = AbiType.getType(input['type'] as String).decode(
        HEX.decode((input['data'] as String).replaceFirst(RegExp(r'^0x'), '')),
      );
      return normalizeAbiValue(decoded);
    case 'abi.decode-reject':
      try {
        AbiType.getType(input['type'] as String).decode(
          HEX.decode(
            (input['data'] as String).replaceFirst(RegExp(r'^0x'), ''),
          ),
        );
        return false;
      } catch (_) {
        return true;
      }
    case 'embedded.encode':
      final signature = input['function'] as String;
      final name = signature.substring(0, signature.indexOf('('));
      final values = convertAbiValues(signature, input['values'] as List);
      return '0x${HEX.encode(contractAbi(input['contract'] as String).encodeFunction(name, values))}';
    case 'embedded.build':
      return buildTemplate(
        input['builder'] as String,
        input['arguments'] as List,
      );
    case 'account-block.hash':
      return BlockUtils.getTransactionHash(accountBlock(input)).toString();
    case 'account-block.sign-hash':
      final pair = KeyPair(HEX.decode(input['privateKeyHex'] as String));
      return HEX.encode(await pair.sign(HEX.decode(input['hash'] as String)));
    case 'pow.verify':
      throw UnsupportedError(
        'the official Dart SDK exposes generation but no PoW verification operation',
      );
    case 'transport.request':
    case 'transport.subscription-params':
    case 'transport.subscription-notification':
    case 'transport.error':
      throw UnsupportedError(
        'the Dart SDK exposes no portable transport normalization operation',
      );
    default:
      throw UnsupportedError('unsupported operation ${test['operation']}');
  }
}

dynamic normalizeAbiValue(dynamic value) {
  if (value is BigInt) return value.toString();
  if (value is List<int>) return '0x${HEX.encode(value)}';
  return value;
}

List<int> encodeArguments(List<String> types, List values) {
  if (types.length != values.length) {
    throw ArgumentError('type/value count mismatch');
  }
  final params = <Param>[];
  final converted = <dynamic>[];
  for (var index = 0; index < types.length; index++) {
    final param = Param()
      ..name = 'p$index'
      ..type = AbiType.getType(types[index]);
    params.add(param);
    converted.add(convertAbiValue(types[index], values[index]));
  }
  return Entry('', params, TypeEnum.function).encodeArguments(converted);
}

List convertAbiValues(String signature, List values) {
  final inside = signature.substring(
    signature.indexOf('(') + 1,
    signature.length - 1,
  );
  final types = inside.isEmpty ? <String>[] : inside.split(',');
  return List.generate(
    values.length,
    (index) => convertAbiValue(types[index], values[index]),
  );
}

dynamic convertAbiValue(String type, dynamic value) {
  if (type.endsWith('[]')) {
    final element = type.substring(0, type.length - 2);
    return (value as List)
        .map((item) => convertAbiValue(element, item))
        .toList();
  }
  if (type == 'bytes' || type.startsWith('bytes')) {
    return HEX.decode((value as String).replaceFirst(RegExp(r'^0x'), ''));
  }
  if (type.startsWith('uint') || type.startsWith('int')) {
    return value is int ? value : BigInt.parse(value.toString());
  }
  if (type == 'hash') {
    return (value as String).replaceFirst(RegExp(r'^0x'), '');
  }
  return value;
}

Abi contractAbi(String contract) {
  return {
    'Accelerator': Definitions.accelerator,
    'Bridge': Definitions.bridge,
    'Common': Definitions.common,
    'Htlc': Definitions.htlc,
    'Liquidity': Definitions.liquidity,
    'Pillar': Definitions.pillar,
    'Plasma': Definitions.plasma,
    'Sentinel': Definitions.sentinel,
    'Spork': Definitions.spork,
    'Stake': Definitions.stake,
    'Swap': Definitions.swap,
    'Token': Definitions.token,
  }[contract]!;
}

Future<Map<String, dynamic>> buildTemplate(String id, List a) async {
  final api = EmbeddedApi();
  late AccountBlockTemplate block;
  switch (id) {
    case 'builder.accelerator.addPhase':
      block = api.accelerator.addPhase(
        hash(a[0]),
        str(a[1]),
        str(a[2]),
        str(a[3]),
        integer(a[4]),
        integer(a[5]),
      );
    case 'builder.accelerator.createProject':
      block = api.accelerator.createProject(
        str(a[0]),
        str(a[1]),
        str(a[2]),
        integer(a[3]),
        integer(a[4]),
      );
    case 'builder.accelerator.donate':
      block = api.accelerator.donate(integer(a[0]), zts(a[1]));
    case 'builder.accelerator.updatePhase':
      block = api.accelerator.updatePhase(
        hash(a[0]),
        str(a[1]),
        str(a[2]),
        str(a[3]),
        integer(a[4]),
        integer(a[5]),
      );
    case 'builder.accelerator.voteByName':
      block = api.accelerator.voteByName(hash(a[0]), str(a[1]), number(a[2]));
    case 'builder.accelerator.voteByProdAddress':
      block = api.accelerator.voteByProdAddress(hash(a[0]), number(a[1]));
    case 'builder.bridge.changeAdministrator':
      block = api.bridge.changeAdministrator(address(a[0]));
    case 'builder.bridge.changeTssECDSAPubKey':
      block = api.bridge.changeTssECDSAPubKey(str(a[0]), str(a[1]), str(a[2]));
    case 'builder.bridge.emergency':
      block = api.bridge.emergency();
    case 'builder.bridge.halt':
      block = api.bridge.halt(str(a[0]));
    case 'builder.bridge.nominateGuardians':
      block = api.bridge.nominateGuardians(addresses(a[0]));
    case 'builder.bridge.proposeAdministrator':
      block = api.bridge.proposeAdministrator(address(a[0]));
    case 'builder.bridge.redeem':
      block = api.bridge.redeem(hash(a[0]), number(a[1]));
    case 'builder.bridge.removeNetwork':
      block = api.bridge.removeNetwork(number(a[0]), number(a[1]));
    case 'builder.bridge.removeTokenPair':
      block = api.bridge.removeTokenPair(
        number(a[0]),
        number(a[1]),
        zts(a[2]),
        str(a[3]),
      );
    case 'builder.bridge.revokeUnwrapRequest':
      block = api.bridge.revokeUnwrapRequest(hash(a[0]), number(a[1]));
    case 'builder.bridge.setAllowKeyGen':
      block = api.bridge.setAllowKeyGen(a[0] as bool);
    case 'builder.bridge.setBridgeMetadata':
      block = api.bridge.setBridgeMetadata(str(a[0]));
    case 'builder.bridge.setNetwork':
      block = api.bridge.setNetwork(
        number(a[0]),
        number(a[1]),
        str(a[2]),
        str(a[3]),
        str(a[4]),
      );
    case 'builder.bridge.setNetworkMetadata':
      block = api.bridge.setNetworkMetadata(
        number(a[0]),
        number(a[1]),
        str(a[2]),
      );
    case 'builder.bridge.setOrchestratorInfo':
      block = api.bridge.setOrchestratorInfo(
        number(a[0]),
        number(a[1]),
        number(a[2]),
        number(a[3]),
      );
    case 'builder.bridge.setTokenPair':
      block = api.bridge.setTokenPair(
        number(a[0]),
        number(a[1]),
        zts(a[2]),
        str(a[3]),
        a[4] as bool,
        a[5] as bool,
        a[6] as bool,
        integer(a[7]),
        number(a[8]),
        number(a[9]),
        str(a[10]),
      );
    case 'builder.bridge.unhalt':
      block = api.bridge.unhalt();
    case 'builder.bridge.unwrapToken':
      block = api.bridge.unwrapToken(
        number(a[0]),
        number(a[1]),
        hash(a[2]),
        number(a[3]),
        address(a[4]),
        str(a[5]),
        integer(a[6]),
        str(a[7]),
      );
    case 'builder.bridge.updateWrapRequest':
      block = api.bridge.updateWrapRequest(hash(a[0]), str(a[1]));
    case 'builder.bridge.wrapToken':
      block = api.bridge.wrapToken(
        number(a[0]),
        number(a[1]),
        str(a[2]),
        integer(a[3]),
        zts(a[4]),
      );
    case 'builder.htlc.allowProxyUnlock':
      block = api.htlc.allowProxyUnlock();
    case 'builder.htlc.create':
      block = api.htlc.create(
        dummyToken(zts(a[0])),
        integer(a[1]),
        address(a[2]),
        number(a[3]),
        number(a[4]),
        number(a[5]),
        bytes(a[6]),
      );
    case 'builder.htlc.denyProxyUnlock':
      block = api.htlc.denyProxyUnlock();
    case 'builder.htlc.reclaim':
      block = api.htlc.reclaim(hash(a[0]));
    case 'builder.htlc.unlock':
      block = api.htlc.unlock(hash(a[0]), bytes(a[1]));
    case 'builder.liquidity.cancelLiquidityStake':
      block = api.liquidity.cancelLiquidityStake(hash(a[0]));
    case 'builder.liquidity.changeAdministrator':
      block = api.liquidity.changeAdministrator(address(a[0]));
    case 'builder.liquidity.collectReward':
      block = api.liquidity.collectReward();
    case 'builder.liquidity.emergency':
      block = api.liquidity.emergency();
    case 'builder.liquidity.liquidityStake':
      block = api.liquidity.liquidityStake(
        number(a[0]),
        integer(a[1]),
        zts(a[2]),
      );
    case 'builder.liquidity.nominateGuardians':
      block = api.liquidity.nominateGuardians(addresses(a[0]));
    case 'builder.liquidity.proposeAdministrator':
      block = api.liquidity.proposeAdministrator(address(a[0]));
    case 'builder.liquidity.setAdditionalReward':
      block = api.liquidity.setAdditionalReward(number(a[0]), number(a[1]));
    case 'builder.liquidity.setIsHalted':
      block = api.liquidity.setIsHalted(a[0] as bool);
    case 'builder.liquidity.setTokenTuple':
      block = api.liquidity.setTokenTuple(
        (a[0] as List).cast<String>(),
        integers(a[1]),
        integers(a[2]),
        bigIntegers(a[3]),
      );
    case 'builder.liquidity.unlockLiquidityStakeEntries':
      block = api.liquidity.unlockLiquidityStakeEntries(zts(a[0]));
    case 'builder.pillar.collectRewards':
      block = api.pillar.collectReward();
    case 'builder.pillar.delegate':
      block = api.pillar.delegate(str(a[0]));
    case 'builder.pillar.depositQsr':
      block = api.pillar.depositQsr(integer(a[0]));
    case 'builder.pillar.register':
      block = api.pillar.register(
        str(a[0]),
        address(a[1]),
        address(a[2]),
        number(a[3]),
        number(a[4]),
      );
    case 'builder.pillar.registerLegacy':
      block = api.pillar.registerLegacy(
        str(a[0]),
        address(a[1]),
        address(a[2]),
        str(a[3]),
        str(a[4]),
        number(a[5]),
        number(a[6]),
      );
    case 'builder.pillar.revoke':
      block = api.pillar.revoke(str(a[0]));
    case 'builder.pillar.undelegate':
      block = api.pillar.undelegate();
    case 'builder.pillar.updatePillar':
      block = api.pillar.updatePillar(
        str(a[0]),
        address(a[1]),
        address(a[2]),
        number(a[3]),
        number(a[4]),
      );
    case 'builder.pillar.withdrawQsr':
      block = api.pillar.withdrawQsr();
    case 'builder.plasma.cancel':
      block = api.plasma.cancel(hash(a[0]));
    case 'builder.plasma.fuse':
      block = api.plasma.fuse(address(a[0]), integer(a[1]));
    case 'builder.sentinel.collectRewards':
      block = api.sentinel.collectReward();
    case 'builder.sentinel.depositQsr':
      block = api.sentinel.depositQsr(integer(a[0]));
    case 'builder.sentinel.register':
      block = api.sentinel.register();
    case 'builder.sentinel.revoke':
      block = api.sentinel.revoke();
    case 'builder.sentinel.withdrawQsr':
      block = api.sentinel.withdrawQsr();
    case 'builder.spork.activateSpork':
      block = api.spork.activateSpork(hash(a[0]));
    case 'builder.spork.createSpork':
      block = api.spork.createSpork(str(a[0]), str(a[1]));
    case 'builder.stake.cancel':
      block = api.stake.cancel(hash(a[0]));
    case 'builder.stake.collectReward':
      block = api.stake.collectReward();
    case 'builder.stake.stake':
      block = api.stake.stake(number(a[0]), integer(a[1]));
    case 'builder.swap.retrieveAssets':
      block = api.swap.retrieveAssets(str(a[0]), str(a[1]));
    case 'builder.token.burnToken':
      block = api.token.burnToken(zts(a[0]), integer(a[1]));
    case 'builder.token.issueToken':
      block = api.token.issueToken(
        str(a[0]),
        str(a[1]),
        str(a[2]),
        integer(a[3]),
        integer(a[4]),
        number(a[5]),
        a[6] as bool,
        a[7] as bool,
        a[8] as bool,
      );
    case 'builder.token.mint':
      block = api.token.mintToken(zts(a[0]), integer(a[1]), address(a[2]));
    case 'builder.token.updateToken':
      block = api.token.updateToken(
        zts(a[0]),
        address(a[1]),
        a[2] as bool,
        a[3] as bool,
      );
    default:
      throw UnsupportedError('unmapped builder $id');
  }
  return {
    'blockType': block.blockType,
    'toAddress': block.toAddress.toString(),
    'amount': block.amount.toString(),
    'tokenStandard': block.tokenStandard.toString(),
    'dataHex': HEX.encode(block.data),
  };
}

AccountBlockTemplate accountBlock(Map<String, dynamic> input) {
  final acknowledged = input['momentumAcknowledged'] as Map<String, dynamic>;
  final block = AccountBlockTemplate(blockType: input['blockType'] as int)
    ..version = input['version'] as int
    ..chainIdentifier = input['chainIdentifier'] as int
    ..hash = hash(input['hash'])
    ..previousHash = hash(input['previousHash'])
    ..height = input['height'] as int
    ..momentumAcknowledged = HashHeight(
      hash(acknowledged['hash']),
      acknowledged['height'] as int,
    )
    ..address = address(input['address'])
    ..toAddress = address(input['toAddress'])
    ..amount = integer(input['amount'])
    ..tokenStandard = zts(input['tokenStandard'])
    ..fromBlockHash = hash(input['fromBlockHash'])
    ..data = base64Decode(input['data'] as String)
    ..fusedPlasma = input['fusedPlasma'] as int
    ..difficulty = input['difficulty'] as int
    ..nonce = input['nonce'] as String;
  return block;
}

Token dummyToken(TokenStandard standard) => Token(
  '',
  '',
  '',
  BigInt.zero,
  0,
  emptyAddress,
  standard,
  BigInt.zero,
  false,
  false,
  false,
);

String str(dynamic value) => value as String;
int number(dynamic value) => value as int;
BigInt integer(dynamic value) => BigInt.parse(value.toString());
Hash hash(dynamic value) =>
    Hash.parse(str(value).replaceFirst(RegExp(r'^0x'), ''));
Address address(dynamic value) => Address.parse(str(value));
TokenStandard zts(dynamic value) => TokenStandard.parse(str(value));
List<int> bytes(dynamic value) =>
    HEX.decode(str(value).replaceFirst(RegExp(r'^0x'), ''));
List<Address> addresses(dynamic value) => (value as List).map(address).toList();
List<int> integers(dynamic value) => (value as List).map(number).toList();
List<BigInt> bigIntegers(dynamic value) =>
    (value as List).map(integer).toList();
