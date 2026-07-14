package main

import (
	"crypto/ed25519"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math/big"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"

	sdkabi "github.com/0x3639/znn-sdk-go/abi"
	sdkembeddedapi "github.com/0x3639/znn-sdk-go/api/embedded"
	sdkcrypto "github.com/0x3639/znn-sdk-go/crypto"
	sdkembedded "github.com/0x3639/znn-sdk-go/embedded"
	sdkpow "github.com/0x3639/znn-sdk-go/pow"
	"github.com/0x3639/znn-sdk-go/utils"
	"github.com/0x3639/znn-sdk-go/wallet"
	"github.com/zenon-network/go-zenon/chain/nom"
	"github.com/zenon-network/go-zenon/common/types"
)

type vectorDocument struct {
	Cases []vectorCase `json:"cases"`
}

type vectorCase struct {
	ID        string          `json:"id"`
	Operation string          `json:"operation"`
	Input     json.RawMessage `json:"input"`
}

type resultDocument struct {
	Format         string         `json:"format"`
	Implementation implementation `json:"implementation"`
	Complete       bool           `json:"complete"`
	Results        []result       `json:"results"`
}

type implementation struct {
	Name     string `json:"name"`
	Version  string `json:"version"`
	Language string `json:"language,omitempty"`
	Commit   string `json:"commit,omitempty"`
}

type result struct {
	ID     string `json:"id"`
	Actual any    `json:"actual,omitempty"`
	Error  string `json:"error,omitempty"`
}

func main() {
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "usage: go run ./adapter /path/to/conformance/vectors")
		os.Exit(2)
	}
	files, err := filepath.Glob(filepath.Join(os.Args[1], "*.json"))
	check(err)
	sort.Strings(files)
	out := resultDocument{
		Format: "znn-sdk-results/1",
		Implementation: implementation{
			Name: "0x3639/znn-sdk-go", Version: "v0.1.19", Language: "Go",
			Commit: "f1c07f638dcfe82a311da1149199e042c61f98a6",
		},
		Complete: true,
	}
	for _, file := range files {
		data, err := os.ReadFile(file)
		check(err)
		var document vectorDocument
		check(json.Unmarshal(data, &document))
		for _, c := range document.Cases {
			actual, err := dispatch(c)
			entry := result{ID: c.ID, Actual: actual}
			if err != nil {
				entry.Actual = nil
				entry.Error = err.Error()
			}
			out.Results = append(out.Results, entry)
		}
	}
	encoder := json.NewEncoder(os.Stdout)
	encoder.SetIndent("", "  ")
	check(encoder.Encode(out))
}

func check(err error) {
	if err != nil {
		panic(err)
	}
}

func inputMap(raw json.RawMessage) (map[string]any, error) {
	var input map[string]any
	err := json.Unmarshal(raw, &input)
	return input, err
}

func dispatch(c vectorCase) (any, error) {
	in, err := inputMap(c.Input)
	if err != nil {
		return nil, err
	}
	switch c.Operation {
	case "hash.sha3-256":
		var data []byte
		if value, ok := in["utf8"].(string); ok {
			data = []byte(value)
		} else {
			data, err = hex.DecodeString(stringValue(in, "hex"))
		}
		return hex.EncodeToString(sdkcrypto.DigestDefault(data)), err
	case "address.from-core":
		data, err := hex.DecodeString(stringValue(in, "coreHex"))
		if err != nil {
			return nil, err
		}
		address, err := types.BytesToAddress(data)
		if err != nil {
			return nil, err
		}
		return address.String(), nil
	case "address.from-public-key":
		data, err := hex.DecodeString(stringValue(in, "publicKeyHex"))
		if err != nil {
			return nil, err
		}
		return types.PubKeyToAddress(data).String(), nil
	case "token-standard.from-core":
		data, err := hex.DecodeString(stringValue(in, "coreHex"))
		if err != nil {
			return nil, err
		}
		zts, err := types.BytesToZTS(data)
		if err != nil {
			return nil, err
		}
		return zts.String(), nil
	case "hash-height.to-bytes":
		hash, err := types.HexToHash(stringValue(in, "hash"))
		if err != nil {
			return nil, err
		}
		height, err := strconv.ParseUint(stringValue(in, "height"), 10, 64)
		if err != nil {
			return nil, err
		}
		return hex.EncodeToString(utils.NewHashHeight(hash, height).GetBytes()), nil
	case "amount.to-base-units":
		value, err := utils.ExtractDecimals(stringValue(in, "amount"), int(numberValue(in, "decimals")))
		if err != nil {
			return nil, err
		}
		return value.String(), nil
	case "amount.from-base-units":
		value, ok := new(big.Int).SetString(stringValue(in, "amount"), 10)
		if !ok {
			return nil, fmt.Errorf("invalid integer amount")
		}
		return utils.AddDecimals(value, int(numberValue(in, "decimals"))), nil
	case "wallet.from-private-key":
		seed, err := hex.DecodeString(stringValue(in, "privateKeyHex"))
		if err != nil {
			return nil, err
		}
		kp, err := wallet.NewKeyPairFromSeed(seed)
		if err != nil {
			return nil, err
		}
		publicKey, err := kp.GetPublicKey()
		if err != nil {
			return nil, err
		}
		address, err := kp.GetAddress()
		if err != nil {
			return nil, err
		}
		return map[string]any{"publicKeyHex": hex.EncodeToString(publicKey), "address": address.String()}, nil
	case "wallet.from-entropy":
		entropy, err := hex.DecodeString(stringValue(in, "entropyHex"))
		if err != nil {
			return nil, err
		}
		ks, err := wallet.NewKeyStoreFromEntropy(entropy)
		if err != nil {
			return nil, err
		}
		addresses := make([]string, 0)
		for _, raw := range in["indices"].([]any) {
			kp, err := ks.GetKeyPair(int(raw.(float64)))
			if err != nil {
				return nil, err
			}
			address, err := kp.GetAddress()
			if err != nil {
				return nil, err
			}
			addresses = append(addresses, address.String())
		}
		return map[string]any{"mnemonic": ks.Mnemonic, "addresses": addresses}, nil
	case "keyfile.decrypt":
		keyFile, err := json.Marshal(in["keyFile"])
		if err != nil {
			return nil, err
		}
		ef, err := wallet.FromJSON(keyFile)
		if err != nil {
			return nil, err
		}
		plaintext, err := ef.Decrypt(stringValue(in, "password"))
		if err != nil {
			return nil, err
		}
		entropy, err := extractEntropy(plaintext)
		if err != nil {
			return nil, err
		}
		baseAddress, _ := ef.Metadata["baseAddress"].(string)
		return map[string]any{"entropyHex": hex.EncodeToString(entropy), "baseAddress": baseAddress, "needsUpgrade": true}, nil
	case "abi.selector":
		signature := stringValue(in, "signature")
		return hex.EncodeToString(sdkcrypto.DigestDefault([]byte(signature))[:4]), nil
	case "abi.encode":
		typeNames := stringsFromAny(in["types"])
		values := in["values"].([]any)
		encoded, err := encodeArguments(typeNames, values, false)
		if err != nil {
			return nil, err
		}
		return "0x" + hex.EncodeToString(encoded), nil
	case "abi.reject":
		typeNames := stringsFromAny(in["types"])
		values := in["values"].([]any)
		_, encodeErr := encodeArguments(typeNames, values, false)
		return encodeErr != nil, nil
	case "abi.decode", "abi.decode-reject":
		typeObject, typeErr := sdkabi.GetType(stringValue(in, "type"))
		data, dataErr := hex.DecodeString(strings.TrimPrefix(stringValue(in, "data"), "0x"))
		if c.Operation == "abi.decode-reject" {
			if typeErr != nil || dataErr != nil {
				return true, nil
			}
			_, decodeErr := typeObject.Decode(data, 0)
			return decodeErr != nil, nil
		}
		if typeErr != nil {
			return nil, typeErr
		}
		if dataErr != nil {
			return nil, dataErr
		}
		decoded, err := typeObject.Decode(data, 0)
		if err != nil {
			return nil, err
		}
		return normalizeABIValue(decoded), nil
	case "embedded.encode":
		signature := stringValue(in, "function")
		name, typeNames, err := parseSignature(signature)
		if err != nil {
			return nil, err
		}
		values := in["values"].([]any)
		_, converted, err := abiParams(typeNames, values)
		if err != nil {
			return nil, err
		}
		encoded, err := encodeContractFunction(stringValue(in, "contract"), name, converted)
		if err != nil {
			return nil, err
		}
		return "0x" + hex.EncodeToString(encoded), nil
	case "embedded.build":
		return buildTemplate(stringValue(in, "builder"), in["arguments"].([]any))
	case "account-block.hash":
		block, err := accountBlock(in)
		if err != nil {
			return nil, err
		}
		return utils.GetTransactionHash(block).String(), nil
	case "account-block.sign-hash":
		hash, err := hex.DecodeString(stringValue(in, "hash"))
		if err != nil {
			return nil, err
		}
		seed, err := hex.DecodeString(stringValue(in, "privateKeyHex"))
		if err != nil {
			return nil, err
		}
		privateKey := ed25519.NewKeyFromSeed(seed)
		signature := ed25519.Sign(privateKey, hash)
		return hex.EncodeToString(signature), nil
	case "pow.verify":
		hash, err := types.HexToHash(stringValue(in, "hash"))
		if err != nil {
			return nil, err
		}
		nonceBytes, err := hex.DecodeString(stringValue(in, "nonce"))
		if err != nil {
			return nil, err
		}
		if len(nonceBytes) != 8 {
			return nil, fmt.Errorf("nonce must be 8 bytes")
		}
		nonce := uint64(nonceBytes[0]) | uint64(nonceBytes[1])<<8 | uint64(nonceBytes[2])<<16 | uint64(nonceBytes[3])<<24 |
			uint64(nonceBytes[4])<<32 | uint64(nonceBytes[5])<<40 | uint64(nonceBytes[6])<<48 | uint64(nonceBytes[7])<<56
		return sdkpow.CheckPoW(hash, nonce, uint64(numberValue(in, "difficulty"))), nil
	case "transport.request", "transport.subscription-params", "transport.subscription-notification", "transport.error":
		return nil, fmt.Errorf("unsupported: the Go SDK exposes no portable transport normalization operation")
	default:
		return nil, fmt.Errorf("unsupported operation %s", c.Operation)
	}
}

func normalizeABIValue(value any) any {
	switch typed := value.(type) {
	case *big.Int:
		return typed.String()
	case big.Int:
		return typed.String()
	case []byte:
		return "0x" + hex.EncodeToString(typed)
	default:
		return value
	}
}

func encodeContractFunction(contract, name string, values []any) ([]byte, error) {
	abis := map[string]*sdkabi.Abi{
		"Accelerator": sdkembedded.Accelerator, "Bridge": sdkembedded.Bridge,
		"Common": sdkembedded.Common, "Htlc": sdkembedded.Htlc,
		"Liquidity": sdkembedded.Liquidity, "Pillar": sdkembedded.Pillar,
		"Plasma": sdkembedded.Plasma, "Sentinel": sdkembedded.Sentinel,
		"Spork": sdkembedded.Spork, "Stake": sdkembedded.Stake,
		"Swap": sdkembedded.Swap, "Token": sdkembedded.Token,
	}
	contractABI, ok := abis[contract]
	if !ok {
		return nil, fmt.Errorf("unknown embedded contract %s", contract)
	}
	return contractABI.EncodeFunction(name, values)
}

func extractEntropy(plaintext []byte) ([]byte, error) {
	var object map[string]any
	if json.Unmarshal(plaintext, &object) == nil {
		if value, ok := object["entropy"].(string); ok {
			return hex.DecodeString(strings.TrimPrefix(value, "0x"))
		}
	}
	if decoded, err := hex.DecodeString(string(plaintext)); err == nil {
		return decoded, nil
	}
	if len(plaintext) == 16 || len(plaintext) == 32 {
		return plaintext, nil
	}
	return nil, fmt.Errorf("unsupported decrypted keyfile payload")
}

func parseSignature(signature string) (string, []string, error) {
	open := strings.IndexByte(signature, '(')
	if open < 1 || !strings.HasSuffix(signature, ")") {
		return "", nil, fmt.Errorf("invalid signature %q", signature)
	}
	inside := signature[open+1 : len(signature)-1]
	if inside == "" {
		return signature[:open], []string{}, nil
	}
	return signature[:open], strings.Split(inside, ","), nil
}

func encodeFunction(name string, typeNames []string, values []any) ([]byte, error) {
	params, converted, err := abiParams(typeNames, values)
	if err != nil {
		return nil, err
	}
	return sdkabi.NewAbiFunction(name, params).Encode(converted)
}

func encodeArguments(typeNames []string, values []any, withSelector bool) ([]byte, error) {
	params, converted, err := abiParams(typeNames, values)
	if err != nil {
		return nil, err
	}
	entry := sdkabi.NewEntry("", params, sdkabi.Function)
	return entry.EncodeArguments(converted)
}

func abiParams(typeNames []string, values []any) ([]sdkabi.Param, []any, error) {
	if len(typeNames) != len(values) {
		return nil, nil, fmt.Errorf("type/value count mismatch")
	}
	params := make([]sdkabi.Param, len(typeNames))
	converted := make([]any, len(values))
	for i := range typeNames {
		param, err := sdkabi.NewParam(fmt.Sprintf("p%d", i), typeNames[i])
		if err != nil {
			return nil, nil, err
		}
		params[i] = *param
		converted[i], err = convertABIValue(typeNames[i], values[i])
		if err != nil {
			return nil, nil, err
		}
	}
	return params, converted, nil
}

func convertABIValue(typeName string, value any) (any, error) {
	if strings.HasSuffix(typeName, "[]") {
		element := strings.TrimSuffix(typeName, "[]")
		input := value.([]any)
		output := make([]any, len(input))
		for i := range input {
			converted, err := convertABIValue(element, input[i])
			if err != nil {
				return nil, err
			}
			output[i] = converted
		}
		return output, nil
	}
	switch {
	case typeName == "address":
		return types.ParseAddress(value.(string))
	case typeName == "tokenStandard":
		return types.ParseZTS(value.(string))
	case typeName == "hash":
		return types.HexToHash(strings.TrimPrefix(value.(string), "0x"))
	case typeName == "bytes" || strings.HasPrefix(typeName, "bytes"):
		return hex.DecodeString(strings.TrimPrefix(value.(string), "0x"))
	case strings.HasPrefix(typeName, "uint") || strings.HasPrefix(typeName, "int"):
		text := fmt.Sprint(value)
		if number, ok := value.(float64); ok {
			text = strconv.FormatInt(int64(number), 10)
		}
		parsed, ok := new(big.Int).SetString(text, 10)
		if !ok {
			return nil, fmt.Errorf("invalid ABI integer %q", text)
		}
		return parsed, nil
	default:
		return value, nil
	}
}

func buildTemplate(id string, a []any) (any, error) {
	accelerator := sdkembeddedapi.NewAcceleratorApi(nil)
	bridge := sdkembeddedapi.NewBridgeApi(nil)
	htlc := sdkembeddedapi.NewHtlcApi(nil)
	liquidity := sdkembeddedapi.NewLiquidityApi(nil)
	pillar := sdkembeddedapi.NewPillarApi(nil)
	plasma := sdkembeddedapi.NewPlasmaApi(nil)
	sentinel := sdkembeddedapi.NewSentinelApi(nil)
	spork := sdkembeddedapi.NewSporkApi(nil)
	stake := sdkembeddedapi.NewStakeApi(nil)
	swap := sdkembeddedapi.NewSwapApi(nil)
	token := sdkembeddedapi.NewTokenApi(nil)
	var block *nom.AccountBlock
	switch id {
	case "builder.accelerator.addPhase":
		block = accelerator.AddPhase(hash(a[0]), str(a[1]), str(a[2]), str(a[3]), integer(a[4]), integer(a[5]))
	case "builder.accelerator.createProject":
		block = accelerator.CreateProject(str(a[0]), str(a[1]), str(a[2]), integer(a[3]), integer(a[4]))
	case "builder.accelerator.donate":
		block = accelerator.Donate(integer(a[0]), zts(a[1]))
	case "builder.accelerator.updatePhase":
		block = accelerator.UpdatePhase(hash(a[0]), str(a[1]), str(a[2]), str(a[3]), integer(a[4]), integer(a[5]))
	case "builder.accelerator.voteByName":
		block = accelerator.VoteByName(hash(a[0]), str(a[1]), u8(a[2]))
	case "builder.accelerator.voteByProdAddress":
		block = accelerator.VoteByProducerAddress(hash(a[0]), u8(a[1]))
	case "builder.bridge.changeAdministrator":
		block = bridge.ChangeAdministrator(address(a[0]))
	case "builder.bridge.changeTssECDSAPubKey":
		block = bridge.ChangeTssECDSAPubKey(str(a[0]), str(a[1]), str(a[2]))
	case "builder.bridge.emergency":
		block = bridge.Emergency()
	case "builder.bridge.halt":
		block = bridge.Halt(str(a[0]))
	case "builder.bridge.nominateGuardians":
		block = bridge.NominateGuardians(addresses(a[0]))
	case "builder.bridge.proposeAdministrator":
		block = bridge.ProposeAdministrator(address(a[0]))
	case "builder.bridge.redeem":
		block = bridge.Redeem(hash(a[0]), u32(a[1]))
	case "builder.bridge.removeNetwork":
		block = bridge.RemoveNetwork(u32(a[0]), u32(a[1]))
	case "builder.bridge.removeTokenPair":
		block = bridge.RemoveTokenPair(u32(a[0]), u32(a[1]), zts(a[2]), str(a[3]))
	case "builder.bridge.revokeUnwrapRequest":
		block = bridge.RevokeUnwrapRequest(hash(a[0]), u32(a[1]))
	case "builder.bridge.setAllowKeyGen":
		block = bridge.SetAllowKeygen(a[0].(bool))
	case "builder.bridge.setBridgeMetadata":
		block = bridge.SetBridgeMetadata(str(a[0]))
	case "builder.bridge.setNetwork":
		block = bridge.AddNetwork(u32(a[0]), u32(a[1]), str(a[2]), str(a[3]), str(a[4]))
	case "builder.bridge.setNetworkMetadata":
		block = bridge.SetNetworkMetadata(u32(a[0]), u32(a[1]), str(a[2]))
	case "builder.bridge.setOrchestratorInfo":
		block = bridge.SetOrchestratorInfo(u64(a[0]), u32(a[1]), u32(a[2]), u32(a[3]))
	case "builder.bridge.setTokenPair":
		block = bridge.SetTokenPair(u32(a[0]), u32(a[1]), zts(a[2]), str(a[3]), a[4].(bool), a[5].(bool), a[6].(bool), integer(a[7]), u32(a[8]), u32(a[9]), str(a[10]))
	case "builder.bridge.unhalt":
		block = bridge.Unhalt()
	case "builder.bridge.unwrapToken":
		block = bridge.UnwrapToken(u32(a[0]), u32(a[1]), str(a[5]), hash(a[2]), u32(a[3]), integer(a[6]), address(a[4]), str(a[7]))
	case "builder.bridge.updateWrapRequest":
		block = bridge.UpdateWrapRequest(hash(a[0]), str(a[1]))
	case "builder.bridge.wrapToken":
		block = bridge.WrapToken(u32(a[0]), u32(a[1]), str(a[2]), integer(a[3]), zts(a[4]))
	case "builder.htlc.allowProxyUnlock":
		block = htlc.AllowProxyUnlock()
	case "builder.htlc.create":
		block = htlc.Create(zts(a[0]), integer(a[1]), address(a[2]), i64(a[3]), u8(a[4]), u8(a[5]), bytes(a[6]))
	case "builder.htlc.denyProxyUnlock":
		block = htlc.DenyProxyUnlock()
	case "builder.htlc.reclaim":
		block = htlc.Reclaim(hash(a[0]))
	case "builder.htlc.unlock":
		block = htlc.Unlock(hash(a[0]), bytes(a[1]))
	case "builder.liquidity.cancelLiquidityStake":
		block = liquidity.CancelLiquidity(hash(a[0]))
	case "builder.liquidity.changeAdministrator":
		block = liquidity.ChangeAdministrator(address(a[0]))
	case "builder.liquidity.collectReward":
		block = liquidity.CollectReward()
	case "builder.liquidity.emergency":
		block = liquidity.Emergency()
	case "builder.liquidity.liquidityStake":
		block = liquidity.LiquidityStake(i64(a[0]), integer(a[1]), zts(a[2]))
	case "builder.liquidity.nominateGuardians":
		block = liquidity.NominateGuardians(addresses(a[0]))
	case "builder.liquidity.proposeAdministrator":
		block = liquidity.ProposeAdministrator(address(a[0]))
	case "builder.liquidity.setAdditionalReward":
		block = liquidity.SetAdditionalReward(integer(a[0]), integer(a[1]))
	case "builder.liquidity.setIsHalted":
		block = liquidity.SetIsHalted(a[0].(bool))
	case "builder.liquidity.setTokenTuple":
		block = liquidity.SetTokenTupleMethod(stringsFromAny(a[0]), uint32s(a[1]), uint32s(a[2]), bigInts(a[3]))
	case "builder.liquidity.unlockLiquidityStakeEntries":
		block = liquidity.UnlockLiquidityStakeEntries(zts(a[0]))
	case "builder.pillar.collectRewards":
		block = pillar.CollectReward()
	case "builder.pillar.delegate":
		block = pillar.Delegate(str(a[0]))
	case "builder.pillar.depositQsr":
		block = pillar.DepositQsr(integer(a[0]))
	case "builder.pillar.register":
		block = pillar.Register(str(a[0]), address(a[1]), address(a[2]), u8(a[3]), u8(a[4]))
	case "builder.pillar.registerLegacy":
		block = pillar.RegisterLegacy(str(a[0]), address(a[1]), address(a[2]), u8(a[5]), u8(a[6]), str(a[3]), str(a[4]))
	case "builder.pillar.revoke":
		block = pillar.Revoke(str(a[0]))
	case "builder.pillar.undelegate":
		block = pillar.Undelegate()
	case "builder.pillar.updatePillar":
		block = pillar.UpdatePillar(str(a[0]), address(a[1]), address(a[2]), u8(a[3]), u8(a[4]))
	case "builder.pillar.withdrawQsr":
		block = pillar.WithdrawQsr()
	case "builder.plasma.cancel":
		block = plasma.Cancel(hash(a[0]))
	case "builder.plasma.fuse":
		block = plasma.Fuse(address(a[0]), integer(a[1]))
	case "builder.sentinel.collectRewards":
		block = sentinel.CollectReward()
	case "builder.sentinel.depositQsr":
		block = sentinel.DepositQsr(integer(a[0]))
	case "builder.sentinel.register":
		block = sentinel.Register()
	case "builder.sentinel.revoke":
		block = sentinel.Revoke()
	case "builder.sentinel.withdrawQsr":
		block = sentinel.WithdrawQsr()
	case "builder.spork.activateSpork":
		block = spork.ActivateSpork(hash(a[0]))
	case "builder.spork.createSpork":
		block = spork.CreateSpork(str(a[0]), str(a[1]))
	case "builder.stake.cancel":
		block = stake.Cancel(hash(a[0]))
	case "builder.stake.collectReward":
		block = stake.CollectReward()
	case "builder.stake.stake":
		block = stake.Stake(i64(a[0]), integer(a[1]))
	case "builder.swap.retrieveAssets":
		block = swap.RetrieveAssets(str(a[0]), str(a[1]))
	case "builder.token.burnToken":
		block = token.Burn(zts(a[0]), integer(a[1]))
	case "builder.token.issueToken":
		block = token.IssueToken(str(a[0]), str(a[1]), str(a[2]), integer(a[3]), integer(a[4]), u8(a[5]), a[6].(bool), a[7].(bool), a[8].(bool))
	case "builder.token.mint":
		block = token.Mint(zts(a[0]), integer(a[1]), address(a[2]))
	case "builder.token.updateToken":
		block = token.UpdateToken(zts(a[0]), address(a[1]), a[2].(bool), a[3].(bool))
	default:
		return nil, fmt.Errorf("unmapped builder %s", id)
	}
	amount := "0"
	if block.Amount != nil {
		amount = block.Amount.String()
	}
	return map[string]any{
		"blockType": block.BlockType, "toAddress": block.ToAddress.String(), "amount": amount,
		"tokenStandard": block.TokenStandard.String(), "dataHex": hex.EncodeToString(block.Data),
	}, nil
}

func accountBlock(in map[string]any) (*nom.AccountBlock, error) {
	data, err := base64.StdEncoding.DecodeString(stringValue(in, "data"))
	if err != nil {
		return nil, err
	}
	nonceBytes, err := hex.DecodeString(stringValue(in, "nonce"))
	if err != nil {
		return nil, err
	}
	if len(nonceBytes) != 8 {
		return nil, fmt.Errorf("nonce must be 8 bytes")
	}
	var nonce nom.Nonce
	copy(nonce.Data[:], nonceBytes)
	ack := in["momentumAcknowledged"].(map[string]any)
	amount, ok := new(big.Int).SetString(stringValue(in, "amount"), 10)
	if !ok {
		return nil, fmt.Errorf("invalid amount")
	}
	return &nom.AccountBlock{
		Version: uint64(numberValue(in, "version")), ChainIdentifier: uint64(numberValue(in, "chainIdentifier")),
		BlockType: uint64(numberValue(in, "blockType")), Hash: hash(in["hash"]), PreviousHash: hash(in["previousHash"]),
		Height: uint64(numberValue(in, "height")), MomentumAcknowledged: types.HashHeight{Hash: hash(ack["hash"]), Height: uint64(ack["height"].(float64))},
		Address: address(in["address"]), ToAddress: address(in["toAddress"]), Amount: amount, TokenStandard: zts(in["tokenStandard"]),
		FromBlockHash: hash(in["fromBlockHash"]), Data: data, FusedPlasma: uint64(numberValue(in, "fusedPlasma")),
		Difficulty: uint64(numberValue(in, "difficulty")), Nonce: nonce,
	}, nil
}

func str(v any) string                                 { return v.(string) }
func stringValue(m map[string]any, key string) string  { return str(m[key]) }
func numberValue(m map[string]any, key string) float64 { return m[key].(float64) }
func integer(v any) *big.Int {
	n, ok := new(big.Int).SetString(fmt.Sprint(v), 10)
	if !ok {
		panic("invalid integer")
	}
	return n
}
func hash(v any) types.Hash              { return types.HexToHashPanic(strings.TrimPrefix(str(v), "0x")) }
func address(v any) types.Address        { return types.ParseAddressPanic(str(v)) }
func zts(v any) types.ZenonTokenStandard { return types.ParseZTSPanic(str(v)) }
func bytes(v any) []byte {
	b, err := hex.DecodeString(strings.TrimPrefix(str(v), "0x"))
	check(err)
	return b
}
func i64(v any) int64 {
	if n, ok := v.(float64); ok {
		return int64(n)
	}
	n, _ := strconv.ParseInt(str(v), 10, 64)
	return n
}
func u64(v any) uint64 { return uint64(i64(v)) }
func u32(v any) uint32 { return uint32(i64(v)) }
func u8(v any) uint8   { return uint8(i64(v)) }
func stringsFromAny(v any) []string {
	in := v.([]any)
	out := make([]string, len(in))
	for i := range in {
		out[i] = str(in[i])
	}
	return out
}
func addresses(v any) []types.Address {
	in := v.([]any)
	out := make([]types.Address, len(in))
	for i := range in {
		out[i] = address(in[i])
	}
	return out
}
func uint32s(v any) []uint32 {
	in := v.([]any)
	out := make([]uint32, len(in))
	for i := range in {
		out[i] = u32(in[i])
	}
	return out
}
func bigInts(v any) []*big.Int {
	in := v.([]any)
	out := make([]*big.Int, len(in))
	for i := range in {
		out[i] = integer(in[i])
	}
	return out
}
