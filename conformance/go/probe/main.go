package main

import (
	"encoding/json"
	"fmt"
	"math/big"
	"os"
	"sort"

	sdkabi "github.com/0x3639/znn-sdk-go/abi"
	sdkembedded "github.com/0x3639/znn-sdk-go/api/embedded"
	"github.com/0x3639/znn-sdk-go/rpc_client"
	"github.com/0x3639/znn-sdk-go/utils"
	"github.com/0x3639/znn-sdk-go/wallet"
	"github.com/zenon-network/go-zenon/chain/nom"
	"github.com/zenon-network/go-zenon/common/types"
	"github.com/zenon-network/go-zenon/protocol"
	"github.com/zenon-network/go-zenon/vm/embedded/definition"
)

type vectorDocument struct {
	Cases []struct {
		ID    string `json:"id"`
		Input struct {
			Password string          `json:"password"`
			KeyFile  json.RawMessage `json:"keyFile"`
		} `json:"input"`
	} `json:"cases"`
}

func main() {
	if len(os.Args) != 2 {
		panic("usage: go run ./probe ../vectors/keyfile.json")
	}
	report := map[string]any{}

	_, bytes4Error := sdkabi.NewParam("value", "bytes4")
	_, negativeAmountError := utils.ExtractDecimals("-123.456", 2)
	report["abiBytes4Error"] = errorText(bytes4Error)
	report["abiTypeSupport"] = abiTypeSupport()
	report["abiIntegerBounds"] = abiIntegerBounds()
	report["enumValues"] = enumValues()
	report["negativeAmountError"] = errorText(negativeAmountError)
	report["httpLifecycleError"] = errorText(rpc_client.ValidateWsConnectionURL("http://127.0.0.1:35997"))

	timeChallengeJSON, _ := json.Marshal(sdkembedded.TimeChallengeInfo{})
	fusionJSON, _ := json.Marshal(sdkembedded.FusionEntry{
		QsrAmount: big.NewInt(0), Beneficiary: types.ZeroAddress,
		ExpirationHeight: 0, Id: types.ZeroHash,
	})
	report["timeChallengeJsonKeys"] = objectKeys(timeChallengeJSON)
	report["fusionEntryJsonKeys"] = objectKeys(fusionJSON)

	data, err := os.ReadFile(os.Args[1])
	check(err)
	var vectors vectorDocument
	check(json.Unmarshal(data, &vectors))
	legacy := make([]map[string]any, 0, len(vectors.Cases))
	for _, vector := range vectors.Cases {
		ef, err := wallet.FromJSON(vector.Input.KeyFile)
		if err != nil {
			panic(err)
		}
		plaintext, decryptErr := ef.Decrypt(vector.Input.Password)
		_, keystoreErr := wallet.FromEncryptedFile(ef, vector.Input.Password)
		legacy = append(legacy, map[string]any{
			"id": vector.ID, "rawDecryptError": errorText(decryptErr),
			"plaintextBytes": len(plaintext), "fromEncryptedFileError": errorText(keystoreErr),
		})
	}
	report["legacyKeyfiles"] = legacy

	entropy := make([]byte, 32)
	ks, err := wallet.NewKeyStoreFromEntropy(entropy)
	check(err)
	ef, err := ks.ToEncryptedFile("password", nil)
	check(err)
	generatedJSON, err := ef.ToJSON()
	check(err)
	var generated map[string]any
	check(json.Unmarshal(generatedJSON, &generated))
	argon := generated["crypto"].(map[string]any)["argon2Params"].(map[string]any)
	plaintext, err := ef.Decrypt("password")
	check(err)
	var plaintextObject map[string]any
	plaintextIsJSON := json.Unmarshal(plaintext, &plaintextObject) == nil
	ef.Metadata["baseAddress"] = types.ZeroAddress.String()
	_, tamperedErr := wallet.FromEncryptedFile(ef, "password")
	report["generatedKeyfile"] = map[string]any{
		"argon2ParamKeys": sortedKeys(argon), "plaintextIsJsonObject": plaintextIsJSON,
		"plaintextBytes": len(plaintext), "tamperedBaseAddressError": errorText(tamperedErr),
	}

	encoder := json.NewEncoder(os.Stdout)
	encoder.SetIndent("", "  ")
	check(encoder.Encode(report))
}

func objectKeys(data []byte) []string {
	var object map[string]any
	check(json.Unmarshal(data, &object))
	return sortedKeys(object)
}

func sortedKeys(object map[string]any) []string {
	keys := make([]string, 0, len(object))
	for key := range object {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	return keys
}

func errorText(err error) any {
	if err == nil {
		return nil
	}
	return fmt.Sprint(err)
}

func abiTypeSupport() map[string]any {
	types := []string{
		"address", "bool", "string", "bytes", "hash", "tokenStandard",
		"uint8", "uint256", "int8", "int256", "uint8[]", "uint8[2]",
		"(uint256,string)", "tuple(uint256,string)",
	}
	for size := 1; size <= 32; size++ {
		types = append(types, fmt.Sprintf("bytes%d", size))
	}
	result := make(map[string]any, len(types))
	for _, typeName := range types {
		_, err := sdkabi.GetType(typeName)
		result[typeName] = errorText(err)
	}
	return result
}

func abiIntegerBounds() map[string]any {
	values := []struct {
		id       string
		typeName string
		value    *big.Int
	}{
		{"uint8.max", "uint8", big.NewInt(255)},
		{"uint8.overflow", "uint8", big.NewInt(256)},
		{"uint8.negative", "uint8", big.NewInt(-1)},
		{"int8.max", "int8", big.NewInt(127)},
		{"int8.min", "int8", big.NewInt(-128)},
		{"int8.overflow", "int8", big.NewInt(128)},
		{"int8.underflow", "int8", big.NewInt(-129)},
		{"uint256.overflow", "uint256", new(big.Int).Lsh(big.NewInt(1), 256)},
		{"int256.overflow", "int256", new(big.Int).Lsh(big.NewInt(1), 255)},
		{"int256.underflow", "int256", new(big.Int).Neg(new(big.Int).Add(new(big.Int).Lsh(big.NewInt(1), 255), big.NewInt(1)))},
	}
	result := make(map[string]any, len(values))
	for _, test := range values {
		typeObject, err := sdkabi.GetType(test.typeName)
		if err == nil {
			_, err = typeObject.Encode(test.value)
		}
		result[test.id] = errorText(err)
	}
	return result
}

func enumValues() map[string]any {
	return map[string]any{
		"AcceleratorProjectStatus": map[string]uint8{
			"voting": definition.VotingStatus, "active": definition.ActiveStatus,
			"paid": definition.PaidStatus, "closed": definition.ClosedStatus,
			"completed": definition.CompletedStatus,
		},
		"AcceleratorProjectVote": map[string]uint8{
			"yes": sdkembedded.VoteYes, "no": sdkembedded.VoteNo,
			"abstain": sdkembedded.VoteAbstain,
		},
		"BlockTypeEnum": map[string]int{
			"Unknown": 0, "GenesisReceive": nom.BlockTypeGenesisReceive,
			"UserSend": nom.BlockTypeUserSend, "UserReceive": nom.BlockTypeUserReceive,
			"ContractSend": nom.BlockTypeContractSend, "ContractReceive": nom.BlockTypeContractReceive,
		},
		"ReceiveBlockTypeEnum": map[string]int{
			"GenesisReceive": nom.BlockTypeGenesisReceive, "UserReceive": nom.BlockTypeUserReceive,
			"ContractReceive": nom.BlockTypeContractReceive,
		},
		"SendBlockTypeEnum": map[string]int{
			"UserSend": nom.BlockTypeUserSend, "ContractSend": nom.BlockTypeContractSend,
		},
		"SyncState": map[string]int{
			"Unknown": int(protocol.Unknown), "Syncing": int(protocol.Syncing),
			"SyncDone": int(protocol.SyncDone), "NotEnoughPeers": int(protocol.NotEnoughPeers),
		},
	}
}

func check(err error) {
	if err != nil {
		panic(err)
	}
}
